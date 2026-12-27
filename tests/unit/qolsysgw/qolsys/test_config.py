import unittest

import tests.unit.qolsysgw.qolsys.testenv  # noqa: F401

from qolsys.config import QolsysGatewayConfig
from qolsys.exceptions import QolsysGwConfigError


class TestUnitQolsysGatewayConfig(unittest.TestCase):

    def _base_args(self, **overrides):
        args = {
            'panel_host': 'localhost',
            'panel_token': '<panel_token>',
            'panel_mac': '00:11:22:33:44:55',
        }
        args.update(overrides)
        return args

    def test_unit_disconnect_grace_period_defaults_to_zero(self):
        for override in ({}, {'disconnect_grace_period': None},
                         {'disconnect_grace_period': 0},
                         {'disconnect_grace_period': 0.0}):
            with self.subTest(override=override):
                cfg = QolsysGatewayConfig(self._base_args(**override))
                self.assertEqual(cfg.disconnect_grace_period, 0.0)

    def test_unit_disconnect_grace_period_accepts_positive_number(self):
        cfg_int = QolsysGatewayConfig(
            self._base_args(disconnect_grace_period=15)
        )
        self.assertEqual(cfg_int.disconnect_grace_period, 15.0)

        cfg_float = QolsysGatewayConfig(
            self._base_args(disconnect_grace_period=2.5)
        )
        self.assertEqual(cfg_float.disconnect_grace_period, 2.5)

    def test_unit_disconnect_grace_period_rejects_invalid_values(self):
        for bad_value in (
            -1, -0.1, True, False, 'abc',
            float('nan'), float('inf'), float('-inf'),
        ):
            with self.subTest(bad_value=bad_value):
                with self.assertRaises(QolsysGwConfigError):
                    QolsysGatewayConfig(
                        self._base_args(disconnect_grace_period=bad_value)
                    )
