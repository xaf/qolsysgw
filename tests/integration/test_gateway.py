import asyncio
from unittest import mock

import testenv  # noqa: F401
from testbase import TestQolsysGatewayBase
from testutils.fixtures_data import get_summary
from testutils.mock_types import ISODATE

from gateway import QolsysGateway
from mqtt.exceptions import MqttPluginUnavailableException
from qolsys.events import QolsysEventError


class TestIntegrationQolsysGateway(TestQolsysGatewayBase):

    async def test_integration_gateway_raise_proper_error_if_mqtt_plugin_unavailable(self):
        # Initialize a gateway instance to connect to that panel
        gw = QolsysGateway()
        gw.args = {
            'panel_host': 'localhost',
            'panel_token': '<panel_token>',
        }

        # Override what will be returned as plugins
        gw.PLUGIN_CONFIG = None

        with self.assertRaises(MqttPluginUnavailableException):
            await gw.initialize()

    async def test_integration_gateway_sends_info_message_on_connection(self):
        panel, gw, info = await self._init_panel_and_gw_and_wait(
            return_info=True,
        )

        # Make sure that we got the message, and not a timeout
        self.assertIsNotNone(info)

        self.assertTrue(panel.is_client_connected)

    async def test_integration_gateway_waits_from_start_of_messages(self):
        calls = []

        class MockPanel:
            async def wait_for_next_message(self, **kwargs):
                calls.append(kwargs)
                return {'action': 'INFO'}

        panel = MockPanel()
        gw = object()

        async def mock_init_panel_and_gw(**kwargs):
            return panel, gw

        self._init_panel_and_gw = mock_init_panel_and_gw

        await self._init_panel_and_gw_and_wait()
        await self._init_panel_and_gw_and_wait(return_info=True)

        self.assertDictEqual(
            {
                'timeout': self._TIMEOUT,
                'raise_on_timeout': True,
                'startpos': 0,
            },
            calls[0],
        )
        self.assertDictEqual(
            {
                'timeout': self._TIMEOUT,
                'filters': {'action': 'INFO'},
                'startpos': 0,
            },
            calls[1],
        )

    async def test_integration_gateway_stays_connected_on_non_json_data(self):
        panel, gw = await self._init_panel_and_gw_and_wait()

        await panel.writeline('blah')
        await asyncio.sleep(self._TIMEOUT)

        self.assertTrue(panel.is_client_connected)

    async def test_integration_gateway_stays_connected_on_unknown_json_data(self):
        panel, gw = await self._init_panel_and_gw_and_wait()

        await panel.writeline({'not': 'expected'})
        await asyncio.sleep(self._TIMEOUT)

        self.assertTrue(panel.is_client_connected)

    async def test_integration_gateway_publish_error_on_unknown_json_data(self):
        panel, gw = await self._init_panel_and_gw_and_wait()

        data = {'not': 'expected'}
        await panel.writeline(data)

        topic_prefix = 'homeassistant/sensor/qolsys_panel_last_error'

        state = await gw.wait_for_next_mqtt_publish(
            timeout=self._TIMEOUT,
            filters={'topic': f'{topic_prefix}/state'},
            raise_on_timeout=True,
        )

        attributes = await gw.wait_for_next_mqtt_publish(
            timeout=self._TIMEOUT,
            filters={'topic': f'{topic_prefix}/attributes'},
            raise_on_timeout=True,
            continued=True,
        )

        self.assertEqual(ISODATE, state['payload'])
        self.assertJsonDictEqual(
            {
                'type': 'UnknownQolsysEventException',
                'desc': f'Event type not found for event {data}',
            },
            attributes['payload'],
        )

    async def test_integration_gateway_stays_connected_on_unknown_event_type(self):
        panel, gw = await self._init_panel_and_gw_and_wait()

        await panel.writeline({'event': 'unknown'})
        await asyncio.sleep(self._TIMEOUT)

        self.assertTrue(panel.is_client_connected)

    async def test_integration_gateway_publish_error_on_unknown_event_type(self):
        panel, gw = await self._init_panel_and_gw_and_wait()

        data = {'event': 'unknown'}
        await panel.writeline(data)

        topic_prefix = 'homeassistant/sensor/qolsys_panel_last_error'

        state = await gw.wait_for_next_mqtt_publish(
            timeout=self._TIMEOUT,
            filters={'topic': f'{topic_prefix}/state'},
            raise_on_timeout=True,
        )

        attributes = await gw.wait_for_next_mqtt_publish(
            timeout=self._TIMEOUT,
            filters={'topic': f'{topic_prefix}/attributes'},
            raise_on_timeout=True,
            continued=True,
        )

        self.assertEqual(ISODATE, state['payload'])
        self.assertJsonDictEqual(
            {
                'type': 'UnknownQolsysEventException',
                'desc': f"Event type '{data['event']}' unsupported for event {data}",
            },
            attributes['payload'],
        )

    async def _send_summary_and_wait(self, panel, gw):
        summary = get_summary()
        startpos = len(gw.PUBLISHED.MESSAGES)
        await panel.writeline(summary.event)
        await gw.wait_for_next_mqtt_publish(
            timeout=1.0,
            filters={'topic': 'qolsys/qolsys_panel/event'},
            raise_on_timeout=True,
            startpos=startpos,
        )
        # Allow any synchronous mqtt_publish tasks spawned by MqttUpdater to flush.
        await asyncio.sleep(0.05)

    async def test_integration_gateway_default_grace_period_marks_offline_immediately(self):
        panel, gw = await self._init_panel_and_gw_and_wait()
        try:
            avail_topic = 'homeassistant/alarm_control_panel/qolsys_panel/availability'
            avail_msgs = [
                call.args[1] for call in gw.mqtt_publish_func.call_args_list
                if call.args[0] == avail_topic
            ]
            self.assertEqual(['offline', 'online'], avail_msgs)

            gw.mqtt_publish_func.reset_mock()
            await gw.qolsys_disconnected_callback()
            await asyncio.sleep(0.05)

            avail_msgs = [
                call.args[1] for call in gw.mqtt_publish_func.call_args_list
                if call.args[0] == avail_topic
            ]
            self.assertEqual(['offline'], avail_msgs)
        finally:
            await gw.terminate()
            panel.stop()

    async def test_integration_gateway_grace_period_skips_startup_offline_flap(self):
        panel, gw = await self._init_panel_and_gw_and_wait(
            disconnect_grace_period=0.15,
        )
        try:
            await self._send_summary_and_wait(panel, gw)
            # Wait past the grace period to prove the startup timer was cancelled.
            await asyncio.sleep(0.22)

            avail_topic = 'homeassistant/alarm_control_panel/qolsys_panel/availability'
            avail_msgs = [
                call.args[1] for call in gw.mqtt_publish_func.call_args_list
                if call.args[0] == avail_topic
            ]
            self.assertEqual(['online'], avail_msgs)
        finally:
            await gw.terminate()
            panel.stop()

    async def test_integration_gateway_grace_period_suppresses_brief_socket_reconnect(self):
        panel, gw = await self._init_panel_and_gw_and_wait(
            disconnect_grace_period=0.5,
        )
        try:
            await self._send_summary_and_wait(panel, gw)

            avail_topic = 'homeassistant/alarm_control_panel/qolsys_panel/availability'
            gw.mqtt_publish_func.reset_mock()

            # Simulate a real panel-side socket drop and immediate reconnect.
            old_writer = panel._writer
            panel._writer = None
            old_writer.close()
            await old_writer.wait_closed()

            await panel.wait_for_next_message(
                timeout=1.0,
                filters={'action': 'INFO'},
                raise_on_timeout=True,
                continued=True,
            )
            await self._send_summary_and_wait(panel, gw)
            await asyncio.sleep(0.6)

            avail_msgs = [
                call.args[1] for call in gw.mqtt_publish_func.call_args_list
                if call.args[0] == avail_topic
            ]
            self.assertNotIn('offline', avail_msgs)
            self.assertIn('online', avail_msgs)
        finally:
            await gw.terminate()
            panel.stop()

    async def test_integration_gateway_grace_period_marks_offline_on_connect_drop_loop(self):
        panel, gw = await self._init_panel_and_gw_and_wait(
            disconnect_grace_period=0.25,
        )
        try:
            await self._send_summary_and_wait(panel, gw)

            avail_topic = 'homeassistant/alarm_control_panel/qolsys_panel/availability'
            gw.mqtt_publish_func.reset_mock()

            # Repeated disconnect/connect cycles (and panel ERROR events) without
            # a healthy event must not cancel or reset the grace timer.
            await gw.qolsys_disconnected_callback()
            await asyncio.sleep(0.12)
            await gw.qolsys_connected_callback()
            err_event = QolsysEventError.from_json({
                'event': 'ERROR',
                'error_type': 'user_code',
                'partition_id': 0,
                'description': 'Invalid user code',
                'version': 1,
            })
            await gw.qolsys_event_callback(err_event)
            await gw.qolsys_disconnected_callback()
            # Check at t=0.28s: past original 0.25s deadline, well before a
            # falsely reset deadline of 0.37s.
            await asyncio.sleep(0.16)

            avail_msgs = [
                call.args[1] for call in gw.mqtt_publish_func.call_args_list
                if call.args[0] == avail_topic
            ]
            self.assertEqual(['offline'], avail_msgs)

            # Once a real summary event arrives after expiry, panel recovers online.
            await self._send_summary_and_wait(panel, gw)
            avail_msgs = [
                call.args[1] for call in gw.mqtt_publish_func.call_args_list
                if call.args[0] == avail_topic
            ]
            self.assertEqual(['offline', 'online'], avail_msgs)
        finally:
            await gw.terminate()
            panel.stop()

    async def test_integration_gateway_terminate_cancels_grace_and_blocks_resurrection(self):
        panel, gw = await self._init_panel_and_gw_and_wait(
            disconnect_grace_period=0.1,
        )
        try:
            await self._send_summary_and_wait(panel, gw)

            avail_topic = 'homeassistant/alarm_control_panel/qolsys_panel/availability'
            gw.mqtt_publish_func.reset_mock()

            await gw.qolsys_disconnected_callback()
            await gw.terminate()

            # Late connect/event callbacks after terminate() must not republish online.
            await gw.qolsys_connected_callback()
            await gw.qolsys_event_callback(
                QolsysEventError.from_json({
                    'event': 'ERROR',
                    'error_type': 'test',
                    'partition_id': 0,
                    'description': 'late',
                    'version': 1,
                })
            )
            await asyncio.sleep(0.15)

            avail_msgs = [
                call.args[1] for call in gw.mqtt_publish_func.call_args_list
                if call.args[0] == avail_topic
            ]
            self.assertEqual(['offline'], avail_msgs)
        finally:
            panel.stop()

    async def test_integration_gateway_confirm_retries_if_configure_raises(self):
        panel, gw = await self._init_panel_and_gw_and_wait(
            disconnect_grace_period=0.3,
        )
        try:
            await self._send_summary_and_wait(panel, gw)
            avail_topic = 'homeassistant/alarm_control_panel/qolsys_panel/availability'
            gw.mqtt_publish_func.reset_mock()

            await gw.qolsys_disconnected_callback()
            await gw.qolsys_connected_callback()

            # First configure() attempt fails transiently; next event must retry
            # and publish online without losing the grace timer on failure.
            real_wrap = gw._factory.wrap
            fail_once = {'failed': False}

            def flaky_wrap(obj):
                wrapped = real_wrap(obj)
                if obj is gw._state and not fail_once['failed']:
                    fail_once['failed'] = True
                    wrapped.configure = mock.Mock(side_effect=RuntimeError('broker hiccup'))
                return wrapped

            with mock.patch.object(gw._factory, 'wrap', side_effect=flaky_wrap):
                await self._send_summary_and_wait(panel, gw)
                self.assertFalse(gw._connection_confirmed)

                await self._send_summary_and_wait(panel, gw)
                self.assertTrue(gw._connection_confirmed)

            avail_msgs = [
                call.args[1] for call in gw.mqtt_publish_func.call_args_list
                if call.args[0] == avail_topic
            ]
            self.assertEqual(['online'], avail_msgs)
        finally:
            await gw.terminate()
            panel.stop()
