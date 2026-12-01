#!/bin/sh
exec /research/ICOSP/repo/deploy/project-python -m uvicorn icosp.api:app --host 127.0.0.1 --port 18081 --no-access-log --proxy-headers --forwarded-allow-ips=127.0.0.1
