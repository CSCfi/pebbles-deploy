import logging
import os
import signal
from time import sleep

import kubernetes
from kubernetes.dynamic import DynamicClient
import yaml

import utils
from scaler import Scaler

# global flag to shut down
terminate = False


def handler(signum, frame):
    global terminate
    terminate = True


# last resort: keep well above the longest step between resets, the volume detach retries in openstack_driver
WATCHDOG_TIMEOUT_SEC = 15 * 60


def reset_watchdog():
    signal.alarm(WATCHDOG_TIMEOUT_SEC)


def handle_watchdog(signum, frame):
    # exit without interpreter cleanup, and even if the log write fails or blocks
    signal.signal(signal.SIGALRM, lambda *_: os._exit(1))
    signal.alarm(5)
    try:
        logging.error('no progress in %d seconds, terminating', WATCHDOG_TIMEOUT_SEC)
    finally:
        os._exit(1)


def create_kube_client():
    return kubernetes.config.new_client_from_config(config_file=os.environ.get('KUBECONFIG_FILE', '.kube/config'))


def main():
    logging.basicConfig(
        level=int(os.environ.get('AUTOSCALER_LOGLEVEL', logging.INFO)),
        format='%(levelname)s - %(message)s'
    )
    build = utils.read_first_line_or_none('BUILD')
    build = build if build else 'unknown'
    logging.info(f'Starting autoscaler build {build}')

    global terminate
    # wire our handler to handle SIGTERM for controlled shutdowns by systemd
    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGALRM, handle_watchdog)
    reset_watchdog()

    dc = DynamicClient(create_kube_client())

    config_file = os.environ.get('AUTOSCALER_CONFIG_FILE', 'autoscaler_config.yaml')
    config_file_stat = os.stat(config_file)
    config = yaml.safe_load(open(config_file, 'r'))

    scaler = Scaler(dc, config, heartbeat=reset_watchdog)
    while not terminate:
        reset_watchdog()

        # refresh config if it has been modified
        new_stat = os.stat(config_file)
        if new_stat.st_mtime != config_file_stat.st_mtime:
            config_file_stat = new_stat
            config = yaml.safe_load(open(config_file, 'r'))
            scaler.set_config(config)

        # run actual update
        scaler.update()

        # the idle sleep gets a budget of its own
        reset_watchdog()

        # check signaled termination while sleeping
        for i in range(60):
            if terminate:
                break
            sleep(1)

    logging.info('Stopping autoscaler')


if __name__ == '__main__':
    main()
