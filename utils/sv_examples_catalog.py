# This file is part of project Sverchok.
# SPDX-License-Identifier: GPL3
# License-Filename: LICENSE

"""Filesystem index for the examples menu (independent of Blender's UI)."""

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path


EXAMPLE_EXTENSIONS = {'.json', '.zip'}


def canonical_root(path):
    return str(Path(path).expanduser().resolve())


def menu_identifier(key, legacy=False):
    """Use the whole library and relative path, not just the folder's label.

    The legacy factory has its own namespace because older add-ons register
    those classes themselves. Keep identifiers below Blender's 64-byte limit.
    """
    digest = hashlib.sha256(json.dumps(key, ensure_ascii=True).encode()).hexdigest()[:40]
    prefix = 'SV_MT_ExampleLegacy_' if legacy else 'SV_MT_Example_'
    return prefix + digest


def name_key(name):
    return name.casefold(), name


@dataclass(frozen=True)
class Example:
    provider: str
    root: str
    relative: tuple

    @property
    def filepath(self):
        return str(Path(self.root).joinpath(*self.relative))

    @property
    def label(self):
        return self.relative[-1]

    @property
    def search_label(self):
        return f"{self.provider} / {' / '.join(self.relative)}"

    def matches(self, query):
        # Split on whitespace, and allow terms in any order across the path.
        haystack = self.search_label.casefold()
        return all(word in haystack for word in query.casefold().split())


@dataclass(frozen=True)
class Folder:
    key: tuple
    children: tuple
    examples: tuple

    @property
    def label(self):
        provider, _, relative = self.key
        return relative[-1] if relative else provider


@dataclass(frozen=True)
class Catalog:
    roots: tuple
    folders: dict
    examples: tuple

    def search(self, query):
        return [example for example in self.examples if example.matches(query)]


def scan_catalog(libraries):
    """Index registered (provider, path) pairs in the supplied provider order.

    Walk iteratively; skip directory symlinks to avoid loops. Missing or
    inaccessible directories are harmless, and empty branches are omitted.
    No example contents are read.
    """
    roots = []
    folders = {}
    examples = []
    seen = set()

    for provider, path in libraries:
        try:
            root = canonical_root(path)
        except (OSError, RuntimeError, ValueError):
            continue
        provider = str(provider)
        root_key = (provider, root, ())
        if root_key in seen:
            continue
        seen.add(root_key)

        # First visit the directories, then assemble folders bottom-up.
        pending = [()]
        visited = []
        while pending:
            relative = pending.pop()
            child_names = []
            file_names = []
            try:
                with os.scandir(Path(root).joinpath(*relative)) as entries:
                    for entry in entries:
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                child_names.append(entry.name)
                            elif (Path(entry.name).suffix.lower() in EXAMPLE_EXTENSIONS
                                  and entry.is_file()):
                                file_names.append(entry.name)
                        except OSError:
                            continue
            except OSError:
                continue
            child_names.sort(key=name_key)
            file_names.sort(key=name_key)
            visited.append((relative, child_names, file_names))
            pending.extend(relative + (name,) for name in reversed(child_names))

        for relative, child_names, file_names in reversed(visited):
            key = (provider, root, relative)
            children = tuple(
                child_key for name in child_names
                if (child_key := (provider, root, relative + (name,))) in folders
            )
            files = tuple(Example(provider, root, relative + (name,)) for name in file_names)
            if children or files:
                folders[key] = Folder(key, children, files)
                examples.extend(files)

        if root_key in folders:
            roots.append(root_key)

    provider_order = {key[:2]: index for index, key in enumerate(roots)}
    examples.sort(key=lambda item: (
        provider_order[(item.provider, item.root)],
        tuple(name_key(part) for part in item.relative),
    ))
    return Catalog(tuple(roots), folders, tuple(examples))
