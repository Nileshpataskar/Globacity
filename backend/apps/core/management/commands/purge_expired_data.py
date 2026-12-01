from django.core.management.base import BaseCommand

from apps.core.retention import run_retention


class Command(BaseCommand):
    help = 'Data retention: anonymise old visitor details and delete expired codes, notifications and sessions.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Only count what would be removed')

    def handle(self, *args, **opts):
        report = run_retention(dry_run=opts['dry_run'])
        prefix = 'Would remove' if opts['dry_run'] else 'Removed'
        self.stdout.write(self.style.SUCCESS(f'{prefix}: ' + ', '.join(f'{k.replace("_", " ")} {v}'
                                                                         for k, v in report.items())))
