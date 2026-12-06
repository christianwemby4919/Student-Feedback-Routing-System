import concurrent.futures
import csv
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import sqlite3
import ssl
import statistics
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psutil

PROJECT = Path(__file__).resolve().parents[1]
EVIDENCE = PROJECT / 'local_verification'
SOURCE = PROJECT / 'backend/server.py'
BUILD = 'p27-1.0.0'
PORT = 18097


def week(number):
    path = EVIDENCE / f'Week_{number}'
    for folder in ('Screenshots', 'Run_Records'):
        (path / folder).mkdir(parents=True, exist_ok=True)
    return path


def save(number, name, content):
    path = week(number) / 'Run_Records' / name
    path.write_text(json.dumps(content, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return path


def utc():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Api:
    def __init__(self, base, context=None):
        self.base = base
        self.context = context

    def fetch(self, path, method='GET', body=None, token=''):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        request = Request(self.base + '/api' + path, data=None if body is None else json.dumps(body).encode(),
                          method=method, headers=headers)
        try:
            with urlopen(request, context=self.context, timeout=10) as response:
                return response.status, json.load(response)
        except HTTPError as response:
            return response.code, json.load(response)

    def login(self, name, passwords):
        code, body = self.fetch('/login', 'POST', {'username': name, 'password': passwords[name]})
        assert code == 200, (name, code)
        return body['token']


def provision(folder):
    config = folder / 'accounts.local.json'
    result = subprocess.run([sys.executable, str(SOURCE), '--accounts', str(config), '--setup-demo'],
                            capture_output=True, text=True, check=True)
    passwords = dict(line.split() for line in result.stdout.splitlines() if len(line.split()) == 2)
    return config, passwords


@contextmanager
def server(folder, config, port, *, ttl=1800, db=None, tls=None):
    db = db or folder / 'feedback.db'
    env = {**os.environ, 'P27_DEMO_REMINDER': '4', 'P27_DEMO_ESCALATION': '7', 'P27_DEMO_TTL': str(ttl)}
    args = [sys.executable, str(SOURCE), '--db', str(db), '--accounts', str(config),
            '--port', str(port), '--demo-controls']
    if tls:
        args += ['--cert', str(tls[0]), '--key', str(tls[1])]
    with (folder / f'server-{port}.log').open('w+') as out:
        child = subprocess.Popen(args, stdout=out, stderr=out, env=env)
        context = ssl.create_default_context(cafile=str(tls[0])) if tls else None
        api = Api(f'{"https" if tls else "http"}://127.0.0.1:{port}', context=context)
        try:
            for _ in range(50):
                if child.poll() is not None:
                    out.seek(0)
                    raise RuntimeError(out.read())
                try:
                    if api.fetch('/health')[0] == 200:
                        break
                except OSError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError('Server did not become ready')
            yield api, child
        finally:
            child.terminate()
            child.wait(timeout=8)


def certificate(folder):
    cert, key = (folder / name for name in ('local-cert.pem', 'local-key.pem'))
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                    '-keyout', str(key), '-out', str(cert), '-days', '7',
                    '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost,IP:127.0.0.1'],
                    check=True, capture_output=True)
    return cert, key


def api_checks(folder, config, passwords, tls):
    records = []
    def check(week_no, case, expected, response):
        actual, body = response
        result = {'case':case,'expected':expected,'actual':actual,'status':'Passed' if actual == expected else 'Failed'}
        records.append((week_no, result))
        assert actual == expected, result
        return body
    with server(folder, config, PORT) as (api, child):
        s, other, office, unrelated, reviewer, admin = [api.login(identity, passwords) for identity in
            ('student','student2','academic','facilities','reviewer','admin')]
        def submit(mode, text, token=s):
            return api.fetch('/feedback','POST',{'category':'Academic','message':text,'mode':mode},token)
        normal = check(13,'Submit and route',201,submit('normal','Please add more consultation slots.'))
        transient = check(13,'Create temporary delivery scenario',201,submit('transient','Please extend library consultation hours.'))
        permanent = check(13,'Create permanent delivery scenario',201,submit('permanent','Please improve academic notice frequency.'))
        case_id = normal['id']
        path = f'/feedback/{case_id}'
        assert normal['office'] == 'Academic Office'
        check(15,'Closure before acknowledgement is refused',409,api.fetch(path,'PATCH',{'status':'closed'},office))
        check(15,'Reviewer is read-only',403,api.fetch(path,'PATCH',{'status':'acknowledged'},reviewer))
        check(15,'Unrelated coordinator cannot update',403,api.fetch(path,'PATCH',{'status':'acknowledged'},unrelated))
        check(15,'Another student cannot read the case audit',403,api.fetch(path+'/audit',token=other))
        assert check(15,'Another student receives an empty list',200,api.fetch('/feedback',token=other)) == []
        check(15,'Anonymous request requires sign-in',401,api.fetch('/feedback'))
        check(15,'Reject unknown category',400,api.fetch('/feedback','POST',{'category':'unknown','message':'Example text'},s))
        check(15,'Reject short message',400,submit('normal','four'))
        check(15,'Reject long message',400,submit('normal','F'*501))
        check(15,'Accept lower message boundary',201,submit('normal','Fives'))
        check(15,'Accept upper message boundary',201,submit('normal','F'*500))
        queue = check(15,'Office sees its routed case',200,api.fetch('/feedback',token=office))
        assert any(r['id']==case_id for r in queue)
        assert check(15,'Unrelated office sees isolated queue',200,api.fetch('/feedback',token=unrelated)) == []
        check(15,'Acknowledge case',200,api.fetch(path,'PATCH',{'status':'acknowledged'},office))
        check(15,'Require a valid office response',400,api.fetch(path,'PATCH',{'status':'responded','response':'No'},office))
        check(15,'Record office response',200,api.fetch(path,'PATCH',{'status':'responded','response':'New consultation slots are planned.'},office))
        check(15,'Close after response',200,api.fetch(path,'PATCH',{'status':'closed'},office))
        check(15,'Reject repeated closure',409,api.fetch(path,'PATCH',{'status':'closed'},office))
        deadline = time.monotonic() + 30
        while True:
            events = [item['event'] for item in api.fetch(f"/feedback/{permanent['id']}/audit",token=admin)[1]]
            if 'delivery_manual_review_attempt_3' in events and 'unresolved_escalation' in events:
                break
            assert time.monotonic() < deadline, 'Worker timeout'
            time.sleep(0.5)
        cases = {'normal':normal['id'],'temporary':transient['id'],'permanent':permanent['id']}
        case_events = {key:api.fetch(f'/feedback/{case}/audit',token=admin)[1] for key,case in cases.items()}
        expected = {
            'normal':['classified_and_routed','delivery_confirmed_attempt_1','acknowledged','responded','closed'],
            'temporary':['delivery_retry_scheduled_attempt_1','delivery_confirmed_attempt_2'],
            'permanent':['delivery_retry_scheduled_attempt_1','delivery_retry_scheduled_attempt_2',
                         'delivery_manual_review_attempt_3','response_reminder','unresolved_escalation']}
        for key, required in expected.items():
            assert set(required) <= {event['event'] for event in case_events[key]}, key
        check(13,'Administrator resolves manual delivery',200,api.fetch(
            f"/feedback/{permanent['id']}/resolve",'POST',token=admin))
        case_events['permanent'] = api.fetch(f"/feedback/{permanent['id']}/audit",token=admin)[1]
        check(15,'Student cannot run admin worker',403,api.fetch('/worker/run','POST',token=s))
        save(13,'automation_events.json',{'date_utc':utc(),'build':BUILD,'case_ids':cases,'events':case_events,
             'worker_seconds':2,'reminder_seconds':4,'escalation_seconds':7})
        performance(api,s,office,child)
        backup = folder / 'recovery-snapshot.db'
        with sqlite3.connect(folder/'feedback.db') as original, sqlite3.connect(backup) as restored:
            original.backup(restored)
    with server(folder,config,PORT,db=backup) as (api, child):
        student = api.login('student',passwords)
        health = check(16,'Restored API and database passed health check',200,api.fetch('/health'))
        items = check(16,'Student can reopen preserved feedback in restored copy',200,api.fetch('/feedback',token=student))
        case = next(row for row in items if row['id'] == case_id)
        assert case['status']=='closed' and case['response']=='New consultation slots are planned.'
        save(16,'recovery_rehearsal.json',{'date_utc':utc(),'health':health,'method':'SQLite online backup, stopped process, alternate restored DB, restarted local build',
             'case_id':case_id, 'persisted_status':case['status'],'response_matched':True,'snapshot_bytes':backup.stat().st_size})
    with server(folder,config,PORT,ttl=3,tls=tls) as (api,child):
        tls_headers = {}
        with urlopen(api.base+'/api/health',context=api.context,timeout=10) as response:
            tls_headers = {key: response.headers[key] for key in ('Content-Type','Cache-Control','X-Content-Type-Options','X-Frame-Options')}
        check(14,'HTTPS health with hostname and certificate verified',200,api.fetch('/health'))
        check(14,'Wrong password rejected',401,api.fetch('/login','POST',{'username':'student','password':'invalid demo input'}))
        secure_student = api.login('student',passwords)
        check(14,'Authenticated student accesses scoped records',200,api.fetch('/feedback',token=secure_student))
        check(14,'Student cannot open audit administration',403,api.fetch('/logs',token=secure_student))
        check(14,'Invalid session token rejected',401,api.fetch('/feedback',token='invalid-session'))
        time.sleep(3.2)
        check(14,'Expired session rejected',401,api.fetch('/feedback',token=secure_student))
        save(14,'https_and_config.json',{'date_utc':utc(),'build':BUILD,'client_verified_certificate':True,
             'hostname_verified':'127.0.0.1','headers':tls_headers,'accounts':len(passwords),
             'password_storage':'Salted scrypt values, credential material omitted',
             'local_session_expiry_test_seconds':3})
    for number in (13,14,15,16):
        save(number,'verification_results.json',{'date_utc':utc(),'build':BUILD,
             'checks':[check for week_no,check in records if week_no==number]})


def performance(api, student, office, process):
    stats = []
    dataset = []
    proc = psutil.Process(process.pid)
    for label, count, concurrency in (('Ordinary',40,2),('Peak',120,8)):
        def request(index):
            route, token = ('/summary',student) if index % 2 else ('/feedback',office)
            start = time.perf_counter()
            code, _ = api.fetch(route,token=token)
            return route, code, round((time.perf_counter()-start)*1000,2)
        resources_before = proc.cpu_times()
        start = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
            recorded = list(pool.map(request,range(count)))
        duration = time.perf_counter()-start
        resources_after = proc.cpu_times()
        times = sorted(record[2] for record in recorded)
        row = {'workload':label,'requests':count,'concurrency':concurrency,'duration_seconds':round(duration,3),
               'mean_ms':round(statistics.mean(times),2),'p95_ms':times[(95*len(times)+99)//100-1],
               'throughput_rps':round(count/duration,2),'errors':sum(record[1]!=200 for record in recorded),
               'process_cpu_seconds':round(resources_after.user+resources_after.system-resources_before.user-resources_before.system,3),
               'sampled_end_rss_mib':round(proc.memory_info().rss/2**20,2)}
        stats.append(row)
        dataset.extend((label,*record) for record in recorded)
    with (week(16)/'Run_Records'/'workload_requests.csv').open('w',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(('workload','api_route','http_status','elapsed_ms'))
        writer.writerows(dataset)
    save(16,'workload_summary.json',{'date_utc':utc(),'build':BUILD,
         'environment':{'os':platform.system(),'python':platform.python_version(),
                        'sqlite':sqlite3.sqlite_version,'host':'Loopback in Linux workspace',
                        'logical_cores_visible':os.cpu_count()},
         'model':'Read-only 50/50 scoped office queue and student summary, tiny synthetic dataset',
         'limits':'Short loopback samples, no external network, no writes in workload, no production-capacity conclusion',
         'measurements':stats})


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='project27-run-') as run:
        root = Path(run)
        config, passwords = provision(root)
        api_checks(root,config,passwords,certificate(root))
        print('API automation, protected transport, regression, workload, and restore checks ran.')
