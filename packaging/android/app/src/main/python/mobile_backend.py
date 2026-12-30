"""Android-only, loopback HTTP adapter around the unchanged ledger engine.

Never opens the desktop ledger. Each Android install has a private SQLite file.
AI chat invokes only the existing read-only ledger reporting code.
"""
import json
import mimetypes
import secrets
import threading
from calendar import monthrange
from datetime import date
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from core.ai_finance import ledger_answer
from core.errors import FinanceError, InvalidInput, RecordNotFound, StaleRevision, DuplicateRecord
from core.finance_service import FinanceService
from core.insights import financial_insights
from database.initialize import initialize

_SERVERS = []


def monetary_strings(value):
    if isinstance(value, dict):
        return {key: str(item) if key.endswith('_minor') and item is not None else monetary_strings(item)
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [monetary_strings(item) for item in value]
    return value


def offline_help(question):
    text = question.casefold()
    topics = [
        (('calculator', 'calculate'), 'Calculator', 'Open Calculator from the navigation. It works locally and does not create or change transactions.'),
        (('delete', 'void', 'history'), 'Transaction history', 'Delete excludes a transaction from active balances and spending. Its transaction and audit history remain in this device ledger.'),
        (('scheduled', 'future'), 'Scheduled transactions', 'Transactions dated after today are scheduled. They are excluded from actual balances, spending and ledger chat totals until their date.'),
        (('export', 'csv'), 'CSV export', 'Open Transactions and choose Export. Choose the date range to export; the current search and filters also apply, including matching results on later pages.'),
        (('budget',), 'Budgets', 'Open Accounts to view the overall budget. Edit limit changes the selected month budget. New budget can add a category limit.'),
        (('offline', 'pc', 'computer', 'data', 'sync'), 'Android data', 'This Android app stores its own ledger privately on this phone. It does not require, connect to, or synchronize with the Windows ledger.'),
        (('hello', ' hi', 'hi', 'help'), 'Local assistant', 'Ask about recorded income, expenses, balances, budgets, categories, transfers or a reporting month. Ledger figures are computed locally from this phone database.'),
    ]
    for keywords, title, quote in topics:
        if any(word in text for word in keywords):
            return {'status': 'ok', 'answer': quote,
                    'sources': [{'id': 'android-help', 'quote': quote, 'similarity': 1,
                                 'metadata': {'title': 'Smart Finance Android help', 'section': title}}],
                    'metadata': {'answer_kind': 'knowledge', 'generation_method': 'retrieval'}}
    return {'status': 'insufficient_context',
            'answer': 'This Android build can answer questions about your phone ledger and app features. The desktop knowledge model and document index are not included in this build.',
            'sources': [], 'metadata': {'answer_kind': 'knowledge'}}


def chat(service, payload):
    question = payload.get('question', '')
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 600:
        raise InvalidInput('Enter a question of 1 to 600 characters.')
    turns = payload.get('conversation_context', [])
    if not isinstance(turns, list) or len(turns) > 4 or any(not isinstance(turn, dict) for turn in turns):
        raise InvalidInput('The conversation context is invalid.')
    previous = next((turn for turn in reversed(turns) if turn.get('role') == 'assistant' and turn.get('ledger_question') and turn.get('reporting_month')), {})
    answer = ledger_answer(question.strip(), service, previous_question=previous.get('ledger_question', ''),
                           previous_month=date.fromisoformat(previous['reporting_month']) if previous.get('reporting_month') else None, today=service.reporting_date())
    if answer is not None:
        metadata = answer['metadata']
        if metadata['answer_kind'] == 'ledger' and 'reporting_months' not in metadata:
            metadata.setdefault('ledger_question', question.strip()[:500])
        return answer
    return offline_help(question)


class MobileAPI:
    def __init__(self, service):
        self.service = service

    def dispatch(self, method, path, params, payload, headers):
        service = self.service
        parts = path.removeprefix('/api/').strip('/').split('/')
        group = parts[0]
        resource_id = None
        if len(parts) >= 2 and parts[1].isdigit():
            resource_id = int(parts[1])
        def optional_int(key):
            value = params.get(key)
            return None if value in (None, '') else int(value)
        def archived():
            return params.get('include_archived', 'false').lower() == 'true'
        if method == 'GET':
            if parts == ['profile']: return 200, service.active_profile()
            if group == 'accounts':
                return 200, service.get_account(resource_id) if resource_id else service.list_accounts(include_archived=archived())
            if group == 'categories' and len(parts) == 2:
                return 200, service.list_categories(parts[1], include_archived=archived())
            if group == 'transactions':
                if resource_id:
                    return 200, service.transaction_audit_history(resource_id) if len(parts) == 3 and parts[2] == 'audit' else service.get_transaction(resource_id)
                values = {key: params[key] for key in ('start','end','kind','void_status','sort','search') if params.get(key) not in (None, '')}
                for key in ('account_id', 'category_id'):
                    value = optional_int(key)
                    if value is not None: values[key] = value
                limit = int(params.get('limit', 25))
                if not 1 <= limit <= 200: raise InvalidInput('Choose a page size of 1 to 200.')
                values['limit'] = limit
                cursor = params.get('cursor')
                if cursor:
                    day, marker, identifier = cursor.partition(':')
                    if not marker: raise InvalidInput('The transaction cursor is invalid.')
                    values['after'] = (day, int(identifier))
                result = service.transaction_history(**values)
                if result['next_cursor']:
                    day, identifier = result['next_cursor']
                    result['next_cursor'] = f'{day}:{identifier}'
                return 200, result
            if group == 'budgets':
                if parts == ['budgets','summary']:
                    return 200, service.budget_summary(params['month'], category_id=optional_int('category_id'))
                return 200, service.list_budgets(params['month'], include_archived=archived())
            if group == 'dashboard':
                month = params['month']
                if parts == ['dashboard','categories'] and params.get('kind', 'expense') == 'income':
                    first = date.fromisoformat(month)
                    last = first.replace(day=monthrange(first.year, first.month)[1])
                    rows = service.range_activity(first.isoformat(), last.isoformat(), include_categories=True)['categories']['income']
                    return 200, sorted((row for row in rows if row['spent_minor'] > 0), key=lambda row: (-row['spent_minor'], row['category_id']))
                result = service.dashboard_summary(month, recent_limit=int(params.get('recent_limit', 5)))
                if parts == ['dashboard','categories']: result = result['expense_breakdown']
                elif parts == ['dashboard','recent-transactions']: result = result['recent_transactions']
                return 200, result
            if parts == ['insights']:
                return 200, financial_insights(service, params['month'], periods=int(params.get('months', 6)))
        if method == 'POST':
            if parts == ['ai','chat']: return 200, chat(service, payload)
            if parts == ['accounts']: return 201, {'id': service.create_account(**payload)}
            if parts == ['categories']:
                identifier = service.create_category(**payload)
                return 201, service.get_category(identifier)
            if parts == ['budgets']: return 201, {'id': service.create_budget(**payload)}
            if group == 'transactions' and len(parts) == 2 and parts[1] in ('income','expense','transfer'):
                create = getattr(service, 'create_' + parts[1])
                return 201, {'id': create(**payload, idempotency_key=headers.get('Idempotency-Key'))}
            if group == 'transactions' and resource_id and parts[2:] == ['void']:
                service.void_transaction(resource_id, payload['revision'])
                return 204, None
        if method == 'PATCH' and resource_id:
            if group == 'accounts': service.update_account(resource_id, **payload); return 204, None
            if group == 'budgets': service.update_budget_limit(resource_id, **payload); return 204, None
            if group == 'categories':
                service.rename_category(resource_id, **payload)
                return 200, service.get_category(resource_id)
        if method == 'PUT' and group == 'transactions' and resource_id:
            service.update_transaction(resource_id, **payload)
            return 204, None
        raise RecordNotFound('That app operation is unavailable.')


def make_server(data_directory, web_directory, *, port=0, token=None):
    data = Path(data_directory)
    data.mkdir(parents=True, exist_ok=True)
    ledger = data / 'smart_finance.sqlite3'
    initialize(ledger)
    service = FinanceService(ledger)
    session_token = token or secrets.token_urlsafe(32)
    adapter = MobileAPI(service)

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(web_directory), **kwargs)

        def log_message(self, *_): pass

        def respond(self, status, value):
            body = json.dumps(monetary_strings(value), ensure_ascii=False).encode('utf-8') if value is not None else b''
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

        def handle_app(self):
            split = urlsplit(self.path)
            if split.path.startswith('/api/'):
                if not secrets.compare_digest(self.headers.get('X-SmartFinance-Session', ''), session_token):
                    self.respond(403, {'error': {'code': 'session_required', 'message': 'Use the installed Smart Finance app.'}})
                    return
                origin = self.headers.get('Origin')
                expected_origin = f'http://127.0.0.1:{self.server.server_port}'
                if origin and origin != expected_origin:
                    self.respond(403, {'error': {'code': 'origin_not_allowed', 'message': 'Use the installed Smart Finance app.'}})
                    return
                try:
                    params = {key: values[-1] for key, values in parse_qs(split.query, keep_blank_values=True).items()}
                    payload = {}
                    if self.command in ('POST','PATCH','PUT'):
                        length = int(self.headers.get('Content-Length', '0'))
                        if not 0 <= length <= 32768: raise InvalidInput('The request is too large.')
                        if self.headers.get_content_type() != 'application/json': raise InvalidInput('Supply a JSON request.')
                        payload = json.loads(self.rfile.read(length))
                        if not isinstance(payload, dict): raise InvalidInput('Supply an object request.')
                    status, result = adapter.dispatch(self.command, split.path, params, payload, self.headers)
                    self.respond(status, result)
                except (InvalidInput, ValueError, TypeError, KeyError) as error:
                    message = str(error) if isinstance(error, (InvalidInput, ValueError)) else 'The request fields are invalid.'
                    self.respond(422, {'error': {'code': 'invalid_input', 'message': message}})
                except (StaleRevision, DuplicateRecord) as error:
                    self.respond(409, {'error': {'code': 'conflict', 'message': str(error)}})
                except RecordNotFound as error:
                    self.respond(404, {'error': {'code': 'not_found', 'message': str(error)}})
                except FinanceError as error:
                    self.respond(400, {'error': {'code': 'finance_error', 'message': str(error)}})
                except Exception:
                    self.respond(500, {'error': {'code': 'local_error', 'message': 'The local operation could not be completed.'}})
                return
            if self.command in ('GET','HEAD'):
                if self.command == 'HEAD': super().do_HEAD()
                else: super().do_GET()
            else: self.respond(404, {'error': {'code': 'not_found', 'message': 'Unavailable.'}})

        do_GET = handle_app
        do_POST = handle_app
        do_PATCH = handle_app
        do_PUT = handle_app
        do_HEAD = handle_app

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    server.mobile_service = service
    server.mobile_token = session_token
    return server


def start(data_directory, web_directory):
    if _SERVERS:
        server = _SERVERS[0]
    else:
        # A stable app origin preserves WebView theme, search and filter preferences across restarts.
        server = make_server(data_directory, web_directory, port=56317)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        _SERVERS.append(server)
    return json.dumps({'url': f'http://127.0.0.1:{server.server_port}/', 'token': server.mobile_token})
