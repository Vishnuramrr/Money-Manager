"""Disposable local server for verifying the Android UI bundle on desktop browsers."""
import json
from pathlib import Path
import sys
import tempfile
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / 'packaging/android/app/src/main/python'))
from mobile_backend import make_server
with tempfile.TemporaryDirectory() as temp:
    server = make_server(Path(temp), root / 'packaging/android/app/src/main/assets/web')
    print(json.dumps({'url': f'http://127.0.0.1:{server.server_port}/', 'token': server.mobile_token}), flush=True)
    try: server.serve_forever()
    finally: server.server_close()
