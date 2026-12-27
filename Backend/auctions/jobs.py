from django.conf import settings

if settings.LIVEBID_PGLATER:
    from pglater import scheduler

    from .finalization import close_if_due

    scheduler.job("livebid.finalize")(close_if_due)
