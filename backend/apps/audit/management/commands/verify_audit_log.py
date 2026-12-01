from django.core.management.base import BaseCommand

from apps.audit.services import verify_chain


class Command(BaseCommand):
    help = 'Check that no audit log entry was changed or removed (recomputes the hash chain).'

    def handle(self, *args, **opts):
        checked, broken = verify_chain()
        if broken is None:
            self.stdout.write(self.style.SUCCESS(f'Audit log intact: {checked} entries checked.'))
        else:
            self.stdout.write(self.style.ERROR(f'Audit log broken at entry {broken} (after {checked} good entries).'))
