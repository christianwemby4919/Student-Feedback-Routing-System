"""Run the reported workflow against an isolated HTTP server and SQLite database."""
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

spec = importlib.util.spec_from_file_location(
    'feedback_server', Path(__file__).resolve().parents[1] / 'backend/server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class FeedbackFlowTest(unittest.TestCase):
    def test_submission_visibility_and_closure(self):
        with tempfile.TemporaryDirectory() as folder:
            server.DB_PATH = Path(folder) / 'feedback.db'
            server.initialize()
            password = 'workflow-test-only'
            salt = '01' * 16
            server.CREDENTIALS = {
                name: {'salt': salt, 'hash': server.digest(password, salt)}
                for name in server.ACCOUNTS
            }
            http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                base = f'http://127.0.0.1:{http.server_port}/api'

                def request(path, token='', method='GET', body=None, expected=200):
                    req = Request(base + path, method=method, headers={
                        'Authorization': 'Bearer ' + token,
                        'Content-Type': 'application/json',
                    }, data=None if body is None else json.dumps(body).encode())
                    try:
                        response = urlopen(req, timeout=5)
                    except HTTPError as error:
                        response = error
                    with response:
                        self.assertEqual(response.status, expected)
                        return json.load(response)

                def login(name):
                    return request('/login', method='POST', body={
                        'username': name, 'password': password})['token']

                tokens = {name: login(name) for name in server.ACCOUNTS}
                for token in tokens.values():
                    self.assertEqual(request('/feedback', token), [])
                case = request('/feedback', tokens['student'], 'POST', {
                    'category': 'Academic',
                    'message': 'Please add more consultation slots',
                }, expected=201)
                case_id = case['id']
                self.assertEqual(case['office'], 'Academic Office')
                # Already-signed-in staff must see the submission immediately,
                # even before the notification delivery worker runs.
                for name in ('student', 'academic', 'admin', 'reviewer'):
                    rows = request('/feedback', tokens[name])
                    self.assertEqual([row['id'] for row in rows], [case_id])
                    self.assertEqual(request('/summary', tokens[name])['total'], 1)
                for name in ('student2', 'facilities', 'services'):
                    self.assertEqual(request('/feedback', tokens[name]), [])

                path = f'/feedback/{case_id}'
                request(path, tokens['academic'], 'PATCH', {'status': 'closed'}, expected=409)
                request(path, tokens['reviewer'], 'PATCH', {'status': 'acknowledged'}, expected=403)
                request(path, tokens['academic'], 'PATCH', {'status': 'acknowledged'})
                reply = 'We will open more consultation slots next week'
                request(path, tokens['academic'], 'PATCH', {'status': 'responded', 'response': reply})
                request(path, tokens['academic'], 'PATCH', {'status': 'closed'})
                request('/logout', tokens['student'], 'POST')
                tokens['student'] = login('student')
                for name in ('student', 'academic', 'admin'):
                    record, = request('/feedback', tokens[name])
                    self.assertEqual(record['id'], case_id)
                    self.assertEqual(record['status'], 'closed')
                    self.assertEqual(record['response'], reply)
                self.assertEqual(
                    [event['event'] for event in request(path + '/audit', tokens['student'])],
                    ['classified_and_routed', 'acknowledged', 'responded', 'closed'])
            finally:
                http.shutdown()
                http.server_close()
                thread.join()
                server.SESSIONS.clear()


if __name__ == '__main__':
    unittest.main(verbosity=2)
