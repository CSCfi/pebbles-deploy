import unittest
from unittest import mock
from types import SimpleNamespace

import utils
from image_puller import ImagePuller
from scaler import Scaler


# ---------- Helpers to build fake nodes & pods ----------
def make_node(name, images=None):
    images = images or []
    image_objs = [SimpleNamespace(names=nlist) for nlist in images]
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name),
        status={'images': image_objs}
    )


def make_pod(name, phase, created, images):
    containers = [SimpleNamespace(image=i) for i in images]
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, creationTimestamp=created),
        status=SimpleNamespace(phase=phase),
        spec=SimpleNamespace(containers=containers)
    )


class TestImagePullerUnit(unittest.TestCase):

    def test_find_active_images_filters_running_and_orders_by_recency(self):
        pods = [
            make_pod("old-running", "Running", 1, ["repo/a:1", "repo/b:1"]),
            make_pod("new-running", "Running", 3, ["repo/b:1", "repo/c:1"]),
            make_pod("pending", "Pending", 2, ["repo/d:1"]),
            make_pod("succeeded", "Succeeded", 4, ["repo/e:1"]),
        ]
        res = ImagePuller._find_active_images(pods)
        # Expected: newest running first, de-dup by first occurrence
        self.assertEqual(res, ["repo/b:1", "repo/c:1", "repo/a:1"])

    def test_find_missing_basic(self):
        node_a = make_node("node-a", images=[["repo/a:2"]])
        nodes = [node_a]
        images = ["repo/a:1", "repo/a:2", "repo/b:1"]
        res = ImagePuller._find_missing_node_image_pairs(
            nodes, images, pull_history=set(), ignorelist=[]
        )
        self.assertEqual(res, [(node_a, "repo/a:1"), (node_a, "repo/b:1")])

    def test_find_missing_respects_ignorelist_prefix(self):
        node_a = make_node("node-a")
        nodes = [node_a]
        images = ["repo/a:1", "other/a:1", "repo/b/foo:latest"]
        res = ImagePuller._find_missing_node_image_pairs(
            nodes, images, pull_history=set(), ignorelist=["repo/a"]
        )
        self.assertEqual(res, [(node_a, "other/a:1"), (node_a, "repo/b/foo:latest")])

    def test_find_missing_respects_pull_history(self):
        node_a = make_node("node-a")
        nodes = [node_a]
        images = ["repo/a:1"]
        pull_history = {"node-a:repo/a:1"}
        res = ImagePuller._find_missing_node_image_pairs(
            nodes, images, pull_history=pull_history, ignorelist=[]
        )
        self.assertEqual(res, [])


class TestScalerConfig(unittest.TestCase):

    def test_node_join_timeout_defaults_to_20_minutes(self):
        scaler = Scaler(None, dict(freeMemoryTarget='1 GiB'))
        self.assertEqual(scaler.node_join_timeout_sec, 20 * 60)

    def test_node_join_timeout_from_config(self):
        scaler = Scaler(None, dict(freeMemoryTarget='1 GiB', nodeJoinTimeoutMinutes=30))
        self.assertEqual(scaler.node_join_timeout_sec, 30 * 60)

    def test_node_join_timeout_accepts_numeric_string(self):
        scaler = Scaler(None, dict(freeMemoryTarget='1 GiB', nodeJoinTimeoutMinutes='30'))
        self.assertEqual(scaler.node_join_timeout_sec, 30 * 60)

    def test_node_join_timeout_invalid_values_fall_back_to_default(self):
        for value in (None, '', '20m', 0, -5, True, float('inf'), float('nan'), [30]):
            with self.subTest(value=value):
                scaler = Scaler(None, dict(freeMemoryTarget='1 GiB', nodeJoinTimeoutMinutes=value))
                self.assertEqual(scaler.node_join_timeout_sec, 20 * 60)


class TestScaleUp(unittest.TestCase):

    def setUp(self):
        self.heartbeat = mock.Mock()
        self.scaler = Scaler(None, dict(
            freeMemoryTarget='1 GiB', clusterName='test', volumeSize=10, butaneConfigData={}), self.heartbeat)
        self.osd = self.enterContext(mock.patch('scaler.OpenStackDriver')).return_value
        self.enterContext(mock.patch('scaler.utils.parse_jinja2', return_value=''))
        self.butane = self.enterContext(mock.patch('scaler.subprocess.run')).return_value
        self.butane.returncode = 0
        self.butane.stdout = b'{}'

    def test_butane_failure_skips_provisioning(self):
        self.butane.returncode = 1
        self.butane.stderr = b'bad config'
        self.scaler._scale_up()
        self.osd.create_server.assert_not_called()

    def test_failed_volume_provisioning_deletes_vm(self):
        self.osd.attach_volume.side_effect = RuntimeError('attach failed')
        self.scaler._scale_up()
        node_name = self.osd.create_server.call_args.kwargs['name']
        self.osd.delete_server.assert_called_once_with(node_name)
        self.osd.delete_volume.assert_called_once_with(node_name)

    def test_join_wait_sends_heartbeat(self):
        def joined_nodes():
            name = self.osd.create_server.call_args.kwargs['name']
            return [SimpleNamespace(metadata=SimpleNamespace(name=name))]

        with mock.patch.multiple(
                self.scaler, _refresh_resource_data=mock.DEFAULT, _initialize_fresh_node=mock.DEFAULT,
                _get_initially_tainted_ready_nodes=joined_nodes):
            self.scaler._scale_up()
        self.heartbeat.assert_called_once_with()


class TestStringMethods(unittest.TestCase):

    def test_parse_memspec_to_bytes(self):
        assert utils.parse_memspec_to_bytes('8MiB') == 8 * 1024 * 1024
        assert utils.parse_memspec_to_bytes('8Mi') == 8 * 1024 * 1024
        assert utils.parse_memspec_to_bytes('8MB') == 8 * 1000 * 1000
        assert utils.parse_memspec_to_bytes('1024M') == 1024 * 1000 * 1000
        assert utils.parse_memspec_to_bytes('8k') == 8 * 1000
        assert utils.parse_memspec_to_bytes('8K') == 8 * 1000
        assert utils.parse_memspec_to_bytes('8kB') == 8 * 1000
        assert utils.parse_memspec_to_bytes('8KiB') == 8 * 1024
        assert utils.parse_memspec_to_bytes('64738 ') == 64738

        try:
            utils.parse_memspec_to_bytes('8Kib')
            assert False
        except ValueError:
            pass

        prefixes = ['k', 'M', 'G', 'T']
        postfixes = ['iB', 'i', 'B', '']

        for postfix in postfixes:
            base = utils.UNIT_FACTORS['K' + postfix]
            x = base
            for prefix in prefixes:
                if postfix in ('iB', 'i'):
                    prefix = prefix.upper()
                assert utils.parse_memspec_to_bytes('1' + prefix + postfix) == x
                x *= base


if __name__ == '__main__':
    unittest.main()
