import io
import os
import re
import tempfile
import unittest

import app as app_module


class SchoolAssetSystemTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, 'test_assets.db')
        self.upload_dir = os.path.join(self.temp_dir.name, 'uploads')
        os.makedirs(self.upload_dir, exist_ok=True)

        app_module.DB_PATH = self.db_path
        app_module.app.config['TESTING'] = True
        app_module.app.config['UPLOAD_FOLDER'] = self.upload_dir
        app_module.create_database()
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _get_csrf(self, path='/login'):
        resp = self.client.get(path)
        self.assertEqual(resp.status_code, 200)
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', resp.get_data(as_text=True))
        self.assertIsNotNone(match, f'CSRF token not found on {path}')
        return match.group(1)

    def _login(self, username, password='demo123'):
        token = self._get_csrf('/login')
        return self.client.post(
            '/login',
            data={'username': username, 'password': password, 'csrf_token': token},
            follow_redirects=True,
        )

    def _logout(self):
        token = self._get_csrf('/dashboard')
        return self.client.post('/logout', data={'csrf_token': token}, follow_redirects=True)

    def test_public_home_and_csrf_enforcement(self):
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('School Asset App', resp.get_data(as_text=True))

        # POST without CSRF token must fail with 400
        bad = self.client.post('/login', data={'username': 'admin', 'password': 'demo123'})
        self.assertEqual(bad.status_code, 400)

        # Role-selected login rejects mismatched role
        token = self._get_csrf('/login')
        mismatch = self.client.post(
            '/login',
            data={
                'username': 'teacher',
                'password': 'demo123',
                'selected_role': 'State Admin',
                'csrf_token': token,
            },
        )
        self.assertEqual(mismatch.status_code, 200)
        self.assertIn('assigned to Teacher, not State Admin', mismatch.get_data(as_text=True))

    def test_rbac_teacher_and_maintenance_staff(self):
        # Teacher: can view assets, cannot add asset, cannot view schools or verification
        res = self._login('teacher')
        self.assertIn('Welcome back', res.get_data(as_text=True))
        self.assertEqual(self.client.get('/assets').status_code, 200)
        self.assertEqual(self.client.get('/schools').status_code, 403)
        self.assertEqual(self.client.get('/verification').status_code, 403)

        token = self._get_csrf('/assets')
        denied_add = self.client.post(
            '/assets',
            data={
                'csrf_token': token,
                'school_name': 'GHPS Test',
                'district': 'Mysuru',
                'asset_type': 'Bench',
                'quantity': '10',
                'condition': 'Good',
            },
        )
        self.assertEqual(denied_add.status_code, 403)

        # Teacher CAN submit a maintenance request
        token = self._get_csrf('/maintenance')
        ok_maint = self.client.post(
            '/maintenance',
            data={
                'csrf_token': token,
                'school_name': 'GHPS Test',
                'district': 'Mysuru',
                'asset_type': 'Fan',
                'priority': 'High',
                'description': 'Ceiling fan broken in Room 2',
            },
            follow_redirects=True,
        )
        self.assertEqual(ok_maint.status_code, 200)
        self.assertIn('Ceiling fan broken in Room 2', ok_maint.get_data(as_text=True))
        self._logout()

        # Maintenance Staff: cannot create maintenance issue, CAN update status
        self._login('staff')
        self.assertEqual(self.client.get('/assets').status_code, 403)
        token = self._get_csrf('/maintenance')
        denied_create = self.client.post(
            '/maintenance',
            data={
                'csrf_token': token,
                'school_name': 'X',
                'district': 'Y',
                'asset_type': 'Fan',
                'description': 'Test',
            },
        )
        self.assertEqual(denied_create.status_code, 403)

        status_resp = self.client.post(
            '/maintenance/1/status',
            data={
                'csrf_token': token,
                'status': 'Completed',
                'resolution_notes': 'Replaced capacitor and tested.',
            },
            follow_redirects=True,
        )
        self.assertEqual(status_resp.status_code, 200)
        self.assertIn('Replaced capacitor and tested.', status_resp.get_data(as_text=True))

    def test_schools_assets_crud_and_public_verification(self):
        self._login('admin')
        token = self._get_csrf('/schools')

        # Add school
        r = self.client.post(
            '/schools',
            data={
                'csrf_token': token,
                'school_code': 'KA-TEST-99',
                'school_name': 'GHPS Test Nagar',
                'district': 'Hassan',
                'taluk': 'Hassan',
                'village': 'Test Village',
                'headmaster_name': 'Sri Ravi',
            },
            follow_redirects=True,
        )
        self.assertIn('GHPS Test Nagar', r.get_data(as_text=True))

        # Add asset
        r = self.client.post(
            '/assets',
            data={
                'csrf_token': token,
                'school_name': 'GHPS Test Nagar',
                'district': 'Hassan',
                'asset_type': 'Computer',
                'quantity': '15',
                'condition': 'Good',
            },
            follow_redirects=True,
        )
        self.assertIn('GHPS Test Nagar', r.get_data(as_text=True))
        self._logout()

        # Public report with valid PNG header
        png_bytes = b'\x89PNG\r\n\x1a\n' + b'\x00' * 32
        pub_token = self._get_csrf('/public-report')
        pub_resp = self.client.post(
            '/public-report',
            data={
                'csrf_token': pub_token,
                'school_name': 'GHPS Test Nagar',
                'village': 'Test Village',
                'district': 'Hassan',
                'problem_type': 'Toilet',
                'description': 'Water tap leaking',
                'photo': (io.BytesIO(png_bytes), 'tap.png'),
            },
            content_type='multipart/form-data',
            follow_redirects=True,
        )
        self.assertIn('Water tap leaking', pub_resp.get_data(as_text=True))

        # Reject spoofed file masquerading as PNG
        bad_resp = self.client.post(
            '/public-report',
            data={
                'csrf_token': pub_token,
                'school_name': 'GHPS Test Nagar',
                'village': 'Test Village',
                'district': 'Hassan',
                'problem_type': 'Toilet',
                'description': 'Fake upload',
                'photo': (io.BytesIO(b'<script>alert(1)</script>'), 'evil.png'),
            },
            content_type='multipart/form-data',
            follow_redirects=True,
        )
        self.assertIn('does not match a valid', bad_resp.get_data(as_text=True))

        # District Officer verifies and auto-creates maintenance ticket
        self._login('district')
        v_token = self._get_csrf('/verification')
        v_resp = self.client.post(
            '/verify/1',
            data={
                'csrf_token': v_token,
                'action': 'Approved',
                'verification_notes': 'Verified by DEO',
                'create_maintenance': '1',
            },
            follow_redirects=True,
        )
        self.assertIn('Approved', v_resp.get_data(as_text=True))
        maint_page = self.client.get('/maintenance').get_data(as_text=True)
        self.assertIn('Water tap leaking', maint_page)


if __name__ == '__main__':
    unittest.main()
