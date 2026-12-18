"""Credential compare-and-swap test on a migrated, isolated OWUI_AUTHCHECK schema.

Run under the backend environment with a loopback Oracle Free DATABASE_URL.
Only the generated user's rows are removed.
"""

import asyncio
import os
import secrets
import time
from uuid import uuid4

from sqlalchemy import delete, make_url


async def main():
    url = make_url(os.environ['DATABASE_URL'])
    if (
        url.drivername != 'oracle+oracledb'
        or url.host != '127.0.0.1'
        or url.username != 'OWUI_AUTHCHECK'
        or url.query != {'service_name': 'FREEPDB1'}
    ):
        raise SystemExit('Requires a dedicated local OWUI_AUTHCHECK owner in FREEPDB1.')
    os.environ.update(
        DATABASE_HOST='',
        DATABASE_SCHEMA='',
        DATABASE_TYPE='oracle+oracledb',
        ORACLE_DB_USE_WALLET='false',
        ENABLE_DB_MIGRATIONS='false',
        OFFLINE_MODE='true',
    )
    from open_webui.internal.db import AsyncSessionLocal, async_engine
    from open_webui.models.auth_sessions import AuthSession
    from open_webui.models.auths import Auth, Auths, MfaData
    from open_webui.models.users import User
    from open_webui.utils.auth import create_token, decode_token, get_password_hash, is_valid_token

    uid = str(uuid4())
    email = uid + '@example.invalid'
    now = int(time.time())
    async with AsyncSessionLocal() as db:
        db.add(Auth(id=uid, email=email, password=await get_password_hash(secrets.token_hex(20))))
        db.add(
            User(
                id=uid,
                name='Probe',
                role='user',
                email=email,
                created_at=now,
                updated_at=now,
                last_active_at=now,
                profile_image_url='/user.png',
            )
        )
        await db.commit()
    try:
        for round_number in range(2):
            async with AsyncSessionLocal() as db:
                auth = await Auths.get_auth_by_id(uid, db=db)
                assert (auth.session_stamp is None) == (round_number == 0)
                for field in ('password', 'session_stamp'):
                    stale = auth.model_copy(update={field: str(uuid4())})
                    assert await Auths.update_mfa_by_id(stale, MfaData(), db=db) is None
                new = await Auths.update_mfa_by_id(auth, MfaData(secret=secrets.token_hex(20)), db=db)
                assert new is not None
                assert await Auths.update_mfa_by_id(auth, MfaData(), db=db) is None
                sid = str(uuid4())
                db.add(
                    AuthSession(
                        id=sid,
                        user_id=uid,
                        refresh_token_id=str(uuid4()),
                        data={},
                        created_at=now,
                        updated_at=now,
                        expires_at=now + 600,
                    )
                )
                await db.commit()
            claims = dict(id=uid, typ='session', session_stamp=new.session_stamp, mfa_verified=True)
            tokens = [decode_token(create_token(data)) for data in (claims, dict(claims, sid=sid))]
            for token in tokens:
                assert await is_valid_token(token)
            async with AsyncSessionLocal() as db:
                assert await Auths.revoke_sessions_by_user_id(uid, db=db)
                await db.commit()
                assert await db.get(AuthSession, sid) is None
                after = await Auths.get_auth_by_id(uid, db=db)
                assert after.session_stamp and after.session_stamp != new.session_stamp
                assert after.mfa.secret == new.mfa.secret and after.mfa.revision != new.mfa.revision
            for token in tokens:
                assert not await is_valid_token(token)
            print('PASS MFA CAS, stale revision/password/stamp, session removal, JWT revocation', round_number + 1)
    finally:
        async with AsyncSessionLocal() as db:
            for model, column in [(AuthSession, AuthSession.user_id), (Auth, Auth.id), (User, User.id)]:
                await db.execute(delete(model).where(column == uid))
            await db.commit()
        await async_engine.dispose()


if __name__ == '__main__':
    asyncio.run(main())
