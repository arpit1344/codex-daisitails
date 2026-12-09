import os
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections
from videos.forward_bot import process_next


class Command(BaseCommand):
    help = 'Run the independent link schedule worker; --once performs one due-slot check.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')

    def handle(self, *args, **options):
        while True:
            close_old_connections()
            if os.environ.get('FORWARD_BOT_PROCESS_JOBS', '1') == '1':
                process_next()
            if options['once']: return
            time.sleep(5)
