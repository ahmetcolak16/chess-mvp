import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock

import app


class StartupTerminalTests(unittest.TestCase):
    def test_render_startup_terminal_shows_project_engine_server_and_ready(self):
        output = io.StringIO()
        with redirect_stdout(output):
            app.render_startup_terminal('Stockfish 19', 'http://127.0.0.1:8765')
        rendered = output.getvalue()
        self.assertIn('chess-mvp', rendered)
        self.assertIn('Local Chess Analysis', rendered)
        self.assertIn('Engine', rendered)
        self.assertIn('Stockfish 19', rendered)
        self.assertIn('Server', rendered)
        self.assertIn('http://127.0.0.1:8765', rendered)
        self.assertIn('Ready', rendered)

    def test_render_startup_status_falls_back_cleanly_on_unicode_error(self):
        class AsciiOnlyStream(io.StringIO):
            def write(self, text):
                text.encode('ascii')
                return super().write(text)

        output = AsciiOnlyStream()
        with redirect_stdout(output):
            app.render_startup_status('Stockfish 19', 'http://127.0.0.1:8765')
        rendered = output.getvalue()
        self.assertIn('chess-mvp  Local Chess Analysis', rendered)
        self.assertIn('Engine   Stockfish 19', rendered)
        self.assertIn('Server   http://127.0.0.1:8765', rendered)
        self.assertIn('Status   Ready', rendered)

    def test_clear_terminal_uses_ansi_clear_and_home(self):
        output = io.StringIO()
        with redirect_stdout(output):
            app.clear_terminal()
        self.assertEqual(output.getvalue(), '\033[2J\033[H')

    def test_cleanup_tolerates_terminated_engine_and_is_idempotent(self):
        server = Mock()
        analysis_engine = Mock()
        live_engine = Mock()
        analysis_engine.quit.side_effect = app.chess.engine.EngineTerminatedError()
        previous_analysis_engine = app.ANALYSIS_ENGINE
        previous_live_engine = app.LIVE_ENGINE
        previous_shutdown = app.SHUTDOWN_COMPLETE
        try:
            app.ANALYSIS_ENGINE = analysis_engine
            app.LIVE_ENGINE = live_engine
            app.SHUTDOWN_COMPLETE = False
            app.cleanup_runtime(server)
            app.cleanup_runtime(server)
        finally:
            app.ANALYSIS_ENGINE = previous_analysis_engine
            app.LIVE_ENGINE = previous_live_engine
            app.SHUTDOWN_COMPLETE = previous_shutdown
        server.shutdown.assert_called_once_with()
        server.server_close.assert_called_once_with()
        analysis_engine.quit.assert_called_once_with()
        live_engine.quit.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
