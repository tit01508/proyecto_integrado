"""Settings for isolated Django tests; never connects to Supabase or MySQL."""

import os

os.environ['DJANGO_DEBUG'] = 'true'
os.environ['DJANGO_SECRET_KEY'] = 'test-only-key-not-for-deployment'
os.environ['DJANGO_ALLOWED_HOSTS'] = 'testserver,localhost,127.0.0.1'
os.environ['DATABASE_URL'] = ''
os.environ['SUPABASE_DB_PASSWORD'] = ''

from .settings import *  # noqa: F403

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': ':memory:',
    }
}
