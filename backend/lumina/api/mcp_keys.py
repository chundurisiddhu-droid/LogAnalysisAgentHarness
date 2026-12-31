"""A person's own MCP keys, for the page MCP guide (mcp/keys.py). What a LUMINA Admin does with
everybody's keys is in api/admin.py."""

import uuid

from fastapi import APIRouter, status

from lumina.identity import Db, User
from lumina.mcp import keys
from lumina.models import McpKey
from lumina.schemas import OwnMcpKey, OwnMcpKeyCreated, OwnMcpKeyIn, OwnMcpKeys

router = APIRouter(prefix="/api/v1/mcp-keys", tags=["mcp"])


def _out(row: McpKey) -> OwnMcpKey:
    return OwnMcpKey.model_validate(row)


@router.get("", response_model=OwnMcpKeys)
def own_keys(user: User, db: Db) -> OwnMcpKeys:
    """This person's keys that work, and whether they can make one. With typed names there are none:
    a LUMINA Admin makes the keys then."""
    return OwnMcpKeys(
        can_make=keys.may_make_own(db, user), keys=[_out(k) for k in keys.own_keys(db, user)]
    )


@router.post("", response_model=OwnMcpKeyCreated, status_code=status.HTTP_201_CREATED)
def make_key(body: OwnMcpKeyIn, user: User, db: Db) -> OwnMcpKeyCreated:
    """The key is in this answer only: LUMINA keeps its hash."""
    row, key = keys.make_own(db, user, body.note)
    db.commit()
    return OwnMcpKeyCreated(**_out(row).model_dump(), key=key)


@router.post("/{key_id}/revoke", status_code=status.HTTP_204_NO_CONTENT)
def remove_key(key_id: uuid.UUID, user: User, db: Db) -> None:
    keys.remove_own(db, user, key_id)
    db.commit()
