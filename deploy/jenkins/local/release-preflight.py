import hashlib
import sys

import django

django.setup()

if sys.argv[1] == "migrations":
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    for migration, backwards in plan:
        print(f"{migration.app_label}.{migration.name}")
else:
    from django.contrib.staticfiles.finders import get_finders

    digest = hashlib.sha256()
    seen = set()
    for finder in get_finders():
        files = sorted(finder.list(["CVS", ".*", "*~", "node_modules"]), key=lambda item: item[0])
        for path, storage in files:
            if path in seen:
                continue
            seen.add(path)
            with storage.open(path, "rb") as asset:
                digest.update(path.encode() + b"\0")
                digest.update(hashlib.file_digest(asset, "sha256").digest())
    print(digest.hexdigest())
