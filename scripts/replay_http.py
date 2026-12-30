"""Wrap recorded content for loopback protocol tests only. No live route evidence."""

import json


def reply(handler, model, content):
    message = dict(role="assistant", content=content)
    choice = dict(index=0, finish_reason="stop", message=message)
    raw = json.dumps(dict(model=model, choices=[choice])).encode()
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(raw)))
    handler.end_headers()
    handler.wfile.write(raw)
