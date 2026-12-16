"""Bounded subprocess for manual calendar refresh; never sends notifications."""
from contextlib import redirect_stdout, redirect_stderr
import json
import logging
import os
import sys
from .feishu_worker import connect
from .monitor_accounts import credentials_for_paper
from .openreview_sessions import ReadClient
from .conference_schedules import refresh_shared


def main():
    logging.disable(logging.CRITICAL)
    venue,pid=sys.argv[1:3]
    try:
        with open(os.devnull,'w') as quiet,redirect_stdout(quiet),redirect_stderr(quiet):
            try:
                username,password=credentials_for_paper(pid) if pid else (None,None)
                client=ReadClient(username=username, password=password, allow_login=False)
            except Exception:
                client=ReadClient()
            db=connect(os.getenv('STATE_DB','/data/monitor.sqlite3'))
            try: refresh_shared(db,venue,client,force=True)
            finally: db.close()
        result={'ok':True}
    except Exception: result={'ok':False}
    print(json.dumps(result))


if __name__=='__main__': main()
