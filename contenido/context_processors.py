from django.conf import settings


def app_info(request):
    return {
        'app_version': settings.APP_VERSION,
        'app_developed_by': settings.APP_DEVELOPED_BY,
    }
