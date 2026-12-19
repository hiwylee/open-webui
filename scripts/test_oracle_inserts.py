"""Integration test for a disposable, migrated OWUI_INSERTCHECK schema."""

import asyncio
from uuid import uuid4

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError


async def main():
    async with AsyncSessionLocal() as db:
        if User.__table__.schema or await db.scalar(text('select user from dual')) != 'OWUI_INSERTCHECK':
            raise RuntimeError('Unexpected insert test owner')
    owner, other, pending, archived, resource = [str(uuid4()) for _ in range(5)]
    key = '한' * 476 + resource
    users = [owner, other, pending, archived]
    Config.DEFAULTS['notifications.enable'] = True

    async def send(targets, event=key, commit=True):
        async with AsyncSessionLocal() as db:
            ids = await insert_notifications(
                recipients={i: 'system.announcement' for i in targets},
                event_key=event,
                data={'message': '메시지'},
                db=db,
            )
            if commit:
                await db.commit()
            return ids

    try:
        async with AsyncSessionLocal() as db:
            for uid in users:
                db.add(
                    User(
                        id=uid,
                        name='probe',
                        role='pending' if uid == pending else 'user',
                        archived_at=1 if uid == archived else None,
                    )
                )
            await db.commit()
        pins = await asyncio.gather(*(Pins.insert_pin(owner, 'note', resource) for _ in range(2)))
        assert sorted(pins) == [False, True]
        assert not await Pins.insert_pin(owner, 'note', resource)
        await asyncio.gather(*(Tags.ensure_tags_exist(['blue', 'blue'], owner) for _ in range(2)))
        await asyncio.gather(*(Tags.add_tags_to_resources('note', {resource: ['blue']}, owner) for _ in range(2)))
        async with AsyncSessionLocal() as db:
            for model in [ResourcePin, Tag, ResourceTag]:
                assert await db.scalar(select(func.count()).select_from(model).where(model.user_id == owner)) == 1
            pin_id = await db.scalar(select(ResourcePin.id).where(ResourcePin.user_id == owner))
            try:
                await insert_unique(
                    db,
                    ResourcePin,
                    ['user_id', 'resource_type', 'resource_id'],
                    [dict(id=pin_id, user_id=other, resource_type='note', resource_id=resource, created_at=1)],
                )
            except IntegrityError as exc:
                assert 'ORA-00001' in str(exc.orig)
                await db.rollback()
            else:
                raise AssertionError('Unrelated PK violation ignored')
        print('PASS pin/tag/resource_tag concurrent writes; unrelated PK violation propagated')
        assert await send([owner], commit=False) == {owner}
        assert await send([owner]) == {owner}
        assert await send(users) == {other}
        assert await send(users) == set()
        sends = await asyncio.gather(*(send(users, resource) for _ in range(2)))
        assert {owner, other} == sends[0] | sends[1] and not sends[0] & sends[1]
        async with AsyncSessionLocal() as db:
            rows = (await db.scalars(select(Notification).where(Notification.user_id.in_(users)))).all()
            assert len(rows) == 4 and all(r.data == {'message': '메시지'} for r in rows)
        print('PASS notification eligibility, mixed retry, concurrency, rollback, 512-character event key')
        for char in ('a', '한', '🌐'):
            for length in (255, 256, 512):
                event = resource + char * (length - len(resource))
                assert await send([owner], event) == {owner}
                assert await send([owner], event) == set()
                async with AsyncSessionLocal() as db:
                    saved = await db.scalar(select(Notification.event_key).filter_by(user_id=owner, event_key=event))
                    assert saved == event
            try:
                await send([owner], char * 513)
            except ValueError as exc:
                assert 'Invalid notification occurrence' in str(exc)
            else:
                raise AssertionError('513-character key accepted')
            print(f'PASS {char} 255/256/512 round-trip and dedup; 513 refused')
    finally:
        async with AsyncSessionLocal() as db:
            for model in [Notification, ResourceTag, Tag, ResourcePin]:
                await db.execute(delete(model).where(model.user_id.in_(users)))
            await db.execute(delete(User).where(User.id.in_(users)))
            await db.commit()
        await async_engine.dispose()


if __name__ == '__main__':
    import os
    from sqlalchemy import make_url

    url = make_url(os.environ['DATABASE_URL'])
    if (
        url.drivername != 'oracle+oracledb'
        or url.host != '127.0.0.1'
        or url.username != 'OWUI_INSERTCHECK'
        or url.query != {'service_name': 'FREEPDB1'}
    ):
        raise SystemExit('Requires isolated OWUI_INSERTCHECK on local Oracle Free.')
    os.environ.update(
        DATABASE_HOST='',
        DATABASE_SCHEMA='',
        ORACLE_DB_USE_WALLET='false',
        ENABLE_DB_MIGRATIONS='false',
        OFFLINE_MODE='true',
        DATABASE_TYPE=url.drivername,
    )

    from open_webui.internal.db import AsyncSessionLocal, async_engine
    from open_webui.internal.oracle_insert import insert_unique
    from open_webui.models.config import Config
    from open_webui.models.notifications import Notification, insert_notifications
    from open_webui.models.pins import Pins, ResourcePin
    from open_webui.models.tags import ResourceTag, Tag, Tags
    from open_webui.models.users import User

    asyncio.run(main())
