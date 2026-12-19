"""Review legacy direct memberships. Run with PYTHONPATH=backend and migrations disabled."""

import argparse
import asyncio
import csv
import os
import sys
import time

FIELDS = ('id', 'group_id', 'user_id', 'provider')


async def reconcile(plan=None, *, apply=False):
    from sqlalchemy import select
    from open_webui.models.groups import GroupMember, hierarchy_transaction

    async with hierarchy_transaction() as db:
        if plan is None:
            writer = csv.writer(sys.stdout)
            writer.writerow(FIELDS)
            rows = await db.execute(
                select(GroupMember.id, GroupMember.group_id, GroupMember.user_id)
                .where(GroupMember.oauth_provider.is_(None))
                .order_by(GroupMember.id)
            )
            for row in rows:
                writer.writerow((*row, ''))
            return

        seen = set()
        for item in plan:
            member_id, group_id, user_id, provider = (item[field] for field in FIELDS)
            if (
                not provider
                or not provider.strip()
                or provider != provider.strip()
                or len(provider) > 255
                or member_id in seen
                or None in item
            ):
                raise ValueError('Check the provider and duplicate membership IDs in the reviewed CSV')
            seen.add(member_id)
            grant = await db.get(GroupMember, member_id)
            if (
                grant is None
                or grant.group_id != group_id
                or grant.user_id != user_id
                or grant.oauth_provider is not None
            ):
                raise ValueError('Membership changed or already attributed. Review a fresh inventory.')
            if apply:
                grant.set_grants(grant.provider_grants() | {provider}, manual=False)
                grant.updated_at = int(time.time())
        return len(seen)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reviewed', help='CSV containing only confirmed OAuth-only grants')
    parser.add_argument('--apply', action='store_true', help='Commit the reviewed changes')
    args = parser.parse_args()
    if args.apply and not args.reviewed:
        parser.error('--apply requires --reviewed')
    os.environ['ENABLE_DB_MIGRATIONS'] = 'false'
    if args.reviewed:
        with open(args.reviewed, encoding='utf-8', newline='') as source:
            plan = csv.DictReader(source)
            if tuple(plan.fieldnames or ()) != FIELDS:
                parser.error('Expected id,group_id,user_id,provider columns')
            count = asyncio.run(reconcile(plan, apply=args.apply))
        print('Applied' if args.apply else 'Validated', count, 'memberships')
    else:
        asyncio.run(reconcile())
