from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from rest_framework.test import APITestCase

from .models import (
    BusinessProfile, JobPosting, Quiz, Question, Choice,
    QuizAttempt, JobApplication, Resume,
)


def make_employer(name, verified=True):
    user = User.objects.create_user(name, password='pw-Str0ng!x')
    BusinessProfile.objects.create(user=user, company_name=name, location='X', is_verified=verified)
    return user


def make_worker(name):
    user = User.objects.create_user(name, password='pw-Str0ng!x')
    Resume.objects.create(user=user, location='Village', bio='bio',
                          contact_email=f'{name}@x.com', contact_phone='123')
    return user


def make_job(owner, title='Weaver'):
    return JobPosting.objects.create(title=title, company_name='Co', location='X',
                                     job_type='Full-time', posted_by=owner)


class OwnershipTests(APITestCase):
    def setUp(self):
        self.owner = make_employer('owner')
        self.other = make_employer('other')
        self.job = make_job(self.owner)
        self.quiz = Quiz.objects.create(title='Q', created_by=self.owner, job=self.job)

    def test_other_employer_cannot_edit_or_delete_job(self):
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.patch(f'/api/jobs/{self.job.id}/', {'title': 'Hacked'}).status_code, 403)
        self.assertEqual(self.client.delete(f'/api/jobs/{self.job.id}/').status_code, 403)

    def test_owner_can_edit_job(self):
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.patch(f'/api/jobs/{self.job.id}/', {'title': 'New'}).status_code, 200)

    def test_other_employer_cannot_delete_quiz(self):
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.delete(f'/api/quizzes/{self.quiz.id}/').status_code, 403)

    def test_cannot_attach_quiz_to_someone_elses_job(self):
        self.client.force_authenticate(self.other)
        payload = {'title': 'T', 'job': self.job.id, 'questions': [
            {'text': 'q', 'choices': [{'text': 'a', 'is_correct': True}, {'text': 'b', 'is_correct': False}]}]}
        self.assertEqual(self.client.post('/api/quizzes/', payload, format='json').status_code, 403)

    def test_worker_cannot_create_profile_for_another_user(self):
        worker = make_worker('w')
        self.client.force_authenticate(worker)
        res = self.client.post('/api/businesses/', {'user': self.owner.id, 'company_name': 'Z', 'location': 'L'})
        self.assertEqual(BusinessProfile.objects.filter(user=self.owner).count(), 1)
        if res.status_code == 201:
            self.assertEqual(res.data['user'], worker.id)


class ApplicationTests(APITestCase):
    def setUp(self):
        self.employer = make_employer('emp')
        self.worker = make_worker('wk')
        self.job = make_job(self.employer)

    def test_worker_cannot_forge_score_or_status(self):
        self.client.force_authenticate(self.worker)
        res = self.client.post('/api/applications/', {'job': self.job.id, 'quiz_score': 100, 'status': 'Accepted'})
        self.assertEqual(res.status_code, 201)
        app = JobApplication.objects.get()
        self.assertEqual(app.quiz_score, 0)
        self.assertEqual(app.status, 'Pending')
        res = self.client.patch(f'/api/applications/{app.id}/', {'status': 'Accepted'})
        self.assertEqual(res.status_code, 403)

    def test_quiz_must_be_passed_first(self):
        quiz = Quiz.objects.create(title='Q', created_by=self.employer, job=self.job)
        self.client.force_authenticate(self.worker)
        self.assertEqual(self.client.post('/api/applications/', {'job': self.job.id}).status_code, 400)
        QuizAttempt.objects.create(user=self.worker, quiz=quiz, score=80, passed=True)
        self.assertEqual(self.client.post('/api/applications/', {'job': self.job.id}).status_code, 201)
        self.assertEqual(JobApplication.objects.get().quiz_score, 80)

    def test_employer_can_only_change_status(self):
        app = JobApplication.objects.create(job=self.job, applicant=self.worker, quiz_score=10)
        self.client.force_authenticate(self.employer)
        res = self.client.patch(f'/api/applications/{app.id}/', {'status': 'Accepted', 'quiz_score': 99})
        self.assertEqual(res.status_code, 200)
        app.refresh_from_db()
        self.assertEqual((app.status, app.quiz_score), ('Accepted', 10))

    def test_other_employer_cannot_see_application(self):
        app = JobApplication.objects.create(job=self.job, applicant=self.worker)
        self.client.force_authenticate(make_employer('nosy'))
        self.assertEqual(self.client.patch(f'/api/applications/{app.id}/', {'status': 'Accepted'}).status_code, 404)

    def test_employer_cannot_apply(self):
        self.client.force_authenticate(self.employer)
        self.assertEqual(self.client.post('/api/applications/', {'job': self.job.id}).status_code, 403)


class ResumeSearchPrivacyTests(APITestCase):
    def setUp(self):
        self.employer = make_employer('emp')
        self.worker = make_worker('wk')
        self.client.force_authenticate(self.employer)

    def test_contact_hidden_until_applied(self):
        res = self.client.get('/api/search/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data[0]['contact_email'] if isinstance(res.data, list) else res.data['results'][0]['contact_email'], '')
        JobApplication.objects.create(job=make_job(self.employer), applicant=self.worker)
        res = self.client.get('/api/search/')
        row = res.data[0] if isinstance(res.data, list) else res.data['results'][0]
        self.assertEqual(row['contact_email'], 'wk@x.com')


class QuizSubmitTests(APITestCase):
    def test_submit_is_idempotent(self):
        emp, worker = make_employer('e'), make_worker('w')
        quiz = Quiz.objects.create(title='Q', created_by=emp)
        q = Question.objects.create(quiz=quiz, text='q')
        good = Choice.objects.create(question=q, text='a', is_correct=True)
        self.client.force_authenticate(worker)
        r1 = self.client.post(f'/api/quizzes/{quiz.id}/submit/', {str(q.id): good.id}, format='json')
        r2 = self.client.post(f'/api/quizzes/{quiz.id}/submit/', {str(q.id): good.id}, format='json')
        self.assertEqual(r1.data['score'], 100)
        self.assertTrue(r2.data['already_attempted'])


class VerificationTests(APITestCase):
    def setUp(self):
        self.unverified = make_employer('new', verified=False)
        self.client.force_authenticate(self.unverified)

    def test_unverified_cannot_search_resumes(self):
        self.assertEqual(self.client.get('/api/search/').status_code, 403)

    def test_unverified_cannot_post_jobs(self):
        res = self.client.post('/api/jobs/', {'title': 'T', 'company_name': 'C', 'location': 'L', 'job_type': 'Full-time'})
        self.assertEqual(res.status_code, 403)

    def test_unverified_cannot_generate_quiz(self):
        job = make_job(self.unverified)
        self.assertEqual(self.client.post(f'/api/jobs/{job.id}/generate-quiz/', {'topic': 'x'}).status_code, 403)

    def test_unverified_can_still_view_own_applications(self):
        self.assertEqual(self.client.get('/api/applications/').status_code, 200)

    def test_verified_gains_access(self):
        BusinessProfile.objects.filter(user=self.unverified).update(is_verified=True)
        self.assertEqual(self.client.get('/api/search/').status_code, 200)


class ThrottleTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.client.force_authenticate(make_worker('t'))

    def tearDown(self):
        cache.clear()

    @mock.patch('api.views.get_gemini_model')
    def test_bio_endpoint_is_rate_limited(self, get_model):
        get_model.return_value.generate_content.return_value.text = 'A bio.'
        codes = [self.client.post('/api/generate-bio/', {'text': 'i weave'}).status_code for _ in range(21)]
        self.assertEqual(codes[:20], [200] * 20)
        self.assertEqual(codes[20], 429)


class TokenRefreshTests(APITestCase):
    def test_refresh_keeps_claims_and_rotates(self):
        make_employer('boss')
        login = self.client.post('/api/token/', {'username': 'boss', 'password': 'pw-Str0ng!x'})
        self.assertEqual(login.status_code, 200)
        self.assertIn('refresh', login.data)

        res = self.client.post('/api/token/refresh/', {'refresh': login.data['refresh']})
        self.assertEqual(res.status_code, 200)
        self.assertIn('refresh', res.data)  # rotated

        from rest_framework_simplejwt.tokens import AccessToken
        self.assertTrue(AccessToken(res.data['access'])['is_employer'])

    def test_bad_refresh_token_rejected(self):
        self.assertEqual(self.client.post('/api/token/refresh/', {'refresh': 'nope'}).status_code, 401)


class PaginationTests(APITestCase):
    def setUp(self):
        self.emp = make_employer('pg')
        for i in range(25):
            JobPosting.objects.create(title=f'Job {i}', company_name='Co', location='Pune' if i < 3 else 'Delhi',
                                      job_type='Full-time', posted_by=self.emp)

    def test_jobs_are_paginated(self):
        res = self.client.get('/api/jobs/')
        self.assertEqual(res.data['count'], 25)
        self.assertEqual(len(res.data['results']), 20)
        self.assertIsNotNone(res.data['next'])
        self.assertEqual(len(self.client.get('/api/jobs/?page=2').data['results']), 5)

    def test_page_size_is_capped(self):
        self.assertEqual(len(self.client.get('/api/jobs/?page_size=1000').data['results']), 25)
        self.assertEqual(len(self.client.get('/api/jobs/?page_size=5').data['results']), 5)

    def test_job_search_filters_server_side(self):
        res = self.client.get('/api/jobs/?search=pune')
        self.assertEqual(res.data['count'], 3)

    def test_mine_filter_still_works_with_search(self):
        self.client.force_authenticate(self.emp)
        self.assertEqual(self.client.get('/api/jobs/?mine=true&search=Job 1').data['count'], 11)  # Job 1, 10-19

    def test_applications_and_search_are_paginated(self):
        worker = make_worker('pw')
        for job in JobPosting.objects.all()[:3]:
            JobApplication.objects.create(job=job, applicant=worker)
        self.client.force_authenticate(self.emp)
        self.assertEqual(self.client.get('/api/applications/').data['count'], 3)
        self.assertIn('results', self.client.get('/api/search/').data)


class AuthThrottleTests(APITestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()  # don't leak throttle counters into other tests

    def test_login_is_rate_limited_by_ip(self):
        codes = [self.client.post('/api/token/', {'username': 'x', 'password': 'wrong'}).status_code for _ in range(11)]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)

    def test_spoofed_forwarded_header_does_not_bypass_limit(self):
        for i in range(10):
            self.client.post('/api/token/', {'username': 'x', 'password': 'wrong'}, HTTP_X_FORWARDED_FOR=f'1.2.3.{i}')
        res = self.client.post('/api/token/', {'username': 'x', 'password': 'wrong'}, HTTP_X_FORWARDED_FOR='9.9.9.9')
        self.assertEqual(res.status_code, 429)

    def test_registration_is_rate_limited(self):
        codes = [self.client.post('/api/register/', {'username': f'u{i}', 'password': 'Str0ng-Pass-9x'}).status_code
                 for i in range(11)]
        self.assertEqual(codes[:10], [201] * 10)
        self.assertEqual(codes[10], 429)

    def test_refresh_is_not_throttled(self):
        make_employer('rf')
        refresh = self.client.post('/api/token/', {'username': 'rf', 'password': 'pw-Str0ng!x'}).data['refresh']
        codes = set()
        for _ in range(15):
            res = self.client.post('/api/token/refresh/', {'refresh': refresh})
            codes.add(res.status_code)
            refresh = res.data.get('refresh', refresh)  # refresh tokens are single-use: chain the rotated one
        self.assertEqual(codes, {200})


class LogoutBlacklistTests(APITestCase):
    def setUp(self):
        cache.clear()
        make_worker('lo')
        self.tokens = self.client.post('/api/token/', {'username': 'lo', 'password': 'pw-Str0ng!x'}).data

    def tearDown(self):
        cache.clear()

    def test_logout_revokes_refresh_token(self):
        self.assertEqual(self.client.post('/api/logout/', {'refresh': self.tokens['refresh']}).status_code, 200)
        self.assertEqual(self.client.post('/api/token/refresh/', {'refresh': self.tokens['refresh']}).status_code, 401)

    def test_logout_works_with_expired_access_token_header(self):
        res = self.client.post('/api/logout/', {'refresh': self.tokens['refresh']}, HTTP_AUTHORIZATION='Bearer not-a-valid-token')
        self.assertEqual(res.status_code, 200)

    def test_logout_is_idempotent_and_tolerates_junk(self):
        for body in ({'refresh': self.tokens['refresh']}, {'refresh': self.tokens['refresh']}, {'refresh': 'junk'}, {}):
            self.assertEqual(self.client.post('/api/logout/', body).status_code, 200)

    def test_rotated_out_refresh_token_is_dead(self):
        old = self.tokens['refresh']
        new = self.client.post('/api/token/refresh/', {'refresh': old}).data['refresh']
        self.assertEqual(self.client.post('/api/token/refresh/', {'refresh': old}).status_code, 401)
        self.assertEqual(self.client.post('/api/token/refresh/', {'refresh': new}).status_code, 200)
