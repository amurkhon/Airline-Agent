"""
The debug REST routes show bookings to anyone, so they exist only when DEBUG is true.
Run: python -m unittest tests.test_debug_routes -v
"""
import os
import subprocess
import sys
import unittest


class DebugRoutesTest(unittest.TestCase):
    def paths(self, debug: str) -> str:
        # A new process, because the routes are added when app.main is imported.
        env = {**os.environ, "DATABASE_URL": "postgresql+asyncpg://test:test@localhost/test",
               "GEMINI_API_KEY": "test", "DEBUG": debug}
        code = "from app.main import app; print(*app.openapi()['paths'])"
        return subprocess.run([sys.executable, "-c", code], env=env, check=True, capture_output=True, text=True).stdout

    def test_only_chat_is_public(self):
        self.assertNotIn("/api/bookings", self.paths("false"))
        self.assertNotIn("/api/flights", self.paths("false"))
        self.assertIn("/api/chat", self.paths("false"))

    def test_debug_mode_has_them(self):
        self.assertIn("/api/bookings", self.paths("true"))


if __name__ == "__main__":
    unittest.main()
