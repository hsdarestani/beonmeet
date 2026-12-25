"""Drive real controller callbacks with reordered evidence and durable state."""
import ast
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

source = (Path(__file__).resolve().parents[1]/'app/main.py').read_text()
tree = ast.parse(source)
nodes = [n for n in tree.body if getattr(n, 'name', '') in {'recording_started', 'lane_history'}]
for n in nodes:
    n.decorator_list = []
activity, save_state, notify_capture_progress = AsyncMock(), AsyncMock(), AsyncMock()
Request, Header = object, lambda x: None
INTERNAL_SECRET = 'fixture'
WORKER_AUTH_GUARD_ENABLED = True
FREE_WORKER_URLS = PREMIUM_WORKER_URLS = ['lane']
state = {'launched_events': {}}
exec(compile(ast.Module(body=nodes,type_ignores=[]),'main.py','exec'))

async def main():
    for first, second in [({'captureBytes':88},{'stage':'joined'}),({'stage':'joined'},{'captureBytes':88})]:
        notify_capture_progress.reset_mock()
        job = dict(worker_url='lane', status='joining', chat_id='owner', reserved_seconds=65)
        state['launched_events']['event'] = job
        async def send(payload):
            req = AsyncMock()
            req.json.return_value = dict(payload, eventId='event', userId='owner')
            await recording_started(req, INTERNAL_SECRET)
            await asyncio.sleep(0)
        await send(first)
        await send(first)
        assert not job.get('recording_started_at') and job['status']=='capturing'
        assert not any(c.args[1]=='recording_started' for c in notify_capture_progress.await_args_list)
        await send(second)
        await send(second)
        assert job['status']=='recording' and job['joined_at'] and job['recording_started_at']
        assert sum(c.args[1]=='recording_started' for c in notify_capture_progress.await_args_list)==1
        job['status']='delivering'
        await send(first)
        assert job['status']=='delivering'
asyncio.run(main())
print('JOIN_AND_SAVED_CHUNK_REORDER_REPLAY_PASS')
