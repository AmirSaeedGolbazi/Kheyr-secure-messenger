import os

from django.contrib.staticfiles.finders import find
from django.contrib.staticfiles.storage import StaticFilesStorage


class VersionedStaticStorage(StaticFilesStorage):
    def url(self, name):
        url = super().url(name)
        path = find(name)
        if not path or '?' in url:
            return url
        try:
            version = int(os.path.getmtime(path))
        except OSError:
            return url
        return f'{url}?v={version}'
