import json
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from src.services.identity import lock_tenant
from src.services.knowledge import library
from src.services.knowledge.contracts import (
    DocumentInput,
    FeatureInput,
    Publish,
    SourceInput,
    VersionInput,
)
from src.services.knowledge.models import Document, Fact


def install_knowledge(db, tenant, operator):
    fixture = json.loads(Path(__file__).with_name("demo_knowledge.json").read_text())
    lock_tenant(db, tenant)
    source = library.register_source(db, tenant, SourceInput(**fixture["source"]))
    for feature in fixture["features"]:
        library.register_feature(db, tenant, FeatureInput(**feature))
    exists = select(Document.id).where(
        Document.tenant_id == tenant,
        Document.source_id == source.id,
        Document.external_id == fixture["external_id"],
    )
    if db.scalar(exists):
        return  # A restart must preserve an operator's withdrawal or replacement.
    current = None
    for raw in fixture["versions"]:
        body = VersionInput(**raw)
        at = body.source_published_at
        version = library.import_document(
            db,
            tenant,
            DocumentInput(
                source_id=source.id, external_id=fixture["external_id"], version=body
            ),
            at,
        )
        library.activate_version(
            db, tenant, version.id, current, at + timedelta(minutes=1)
        )
        for fact in db.scalars(
            select(Fact).where(Fact.tenant_id == tenant, Fact.version_id == version.id)
        ):
            library.publish_fact(
                db,
                tenant,
                operator,
                fact.id,
                Publish(text=fact.candidate_text, scope=body.default_scope),
                at + timedelta(minutes=2),
            )
        current = version.id
