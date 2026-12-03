from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from .models import Listen


def period_bounds(period: str, now: datetime | None = None):
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    day = current.date()
    monday = day - timedelta(days=day.weekday())
    if period == "this_week":
        start, end = monday, monday + timedelta(days=7)
    elif period == "last_week":
        start, end = monday - timedelta(days=7), monday
    elif period == "this_month":
        start = day.replace(day=1)
        end = start.replace(year=start.year + (start.month == 12), month=1 if start.month == 12 else start.month + 1)
    elif period == "last_month":
        end = day.replace(day=1)
        start = end.replace(year=end.year - (end.month == 1), month=12 if end.month == 1 else end.month - 1)
    elif period == "this_year":
        start, end = day.replace(month=1, day=1), day.replace(year=day.year + 1, month=1, day=1)
    elif period == "last_year":
        start, end = day.replace(year=day.year - 1, month=1, day=1), day.replace(month=1, day=1)
    elif period == "all_time":
        return None, None
    else:
        raise ValueError("unsupported period")
    return datetime.combine(start, datetime.min.time(), timezone.utc), datetime.combine(end, datetime.min.time(), timezone.utc)


def scoped_listens(session, user_id: str, period: str):
    filters = [Listen.user_id == user_id]
    start, end = period_bounds(period)
    if start is not None:
        filters.extend((Listen.started_at >= start, Listen.started_at < end))
    return filters, start, end


def summary(session, user_id: str, period: str):
    filters, start, end = scoped_listens(session, user_id, period)
    aggregate = session.execute(
        select(
            func.count(Listen.id),
            func.coalesce(func.sum(Listen.listened_seconds), 0),
            func.count(func.distinct(Listen.track_id)),
        ).where(*filters)
    ).one()
    daily = session.execute(
        select(func.date(Listen.started_at), func.count(Listen.id), func.sum(Listen.listened_seconds))
        .where(*filters)
        .group_by(func.date(Listen.started_at))
        .order_by(func.date(Listen.started_at))
    ).all()
    return {
        "period": period,
        "from": start,
        "to": end,
        "listen_count": aggregate[0],
        "listened_seconds": aggregate[1],
        "unique_tracks": aggregate[2],
        "daily": [
            {"date": row[0], "listen_count": row[1], "listened_seconds": row[2] or 0}
            for row in daily
        ],
    }


def top_items(session, user_id: str, kind: str, period: str, limit: int):
    filters, _start, _end = scoped_listens(session, user_id, period)
    if kind == "tracks":
        key = (Listen.track_id, Listen.title, Listen.artist, Listen.album)
    elif kind == "artists":
        key = (Listen.artist, Listen.artist)
    else:
        key = (Listen.album, Listen.album, Listen.artist)
    group_key = key[0]
    rows = session.execute(
        select(
            group_key,
            *key[1:],
            func.count(Listen.id).label("listen_count"),
            func.sum(Listen.listened_seconds).label("listened_seconds"),
        )
        .where(*filters)
        .group_by(*key)
        .order_by(func.count(Listen.id).desc(), func.sum(Listen.listened_seconds).desc(), group_key)
        .limit(limit)
    ).all()
    count_index = len(key)
    result = []
    for row in rows:
        if kind == "artists":
            result.append({
                "name": row[0],
                "listen_count": row[count_index],
                "listened_seconds": row[count_index + 1] or 0,
            })
        else:
            result.append({
                ("track_id" if kind == "tracks" else "album"): row[0],
                "title" if kind == "tracks" else "name": row[1],
                "artist": row[2],
                "listen_count": row[count_index],
                "listened_seconds": row[count_index + 1] or 0,
            })
    return result


def wrapped(session, user_id: str, year: int):
    start = datetime(year, 1, 1, tzinfo=timezone.utc)
    end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    counts = session.execute(
        select(func.count(Listen.id), func.coalesce(func.sum(Listen.listened_seconds), 0))
        .where(Listen.user_id == user_id, Listen.started_at >= start, Listen.started_at < end)
    ).one()
    monthly = session.execute(
        select(
            func.strftime("%m", Listen.started_at),
            func.count(Listen.id),
            func.coalesce(func.sum(Listen.listened_seconds), 0),
        )
        .where(Listen.user_id == user_id, Listen.started_at >= start, Listen.started_at < end)
        .group_by(func.strftime("%m", Listen.started_at))
        .order_by(func.strftime("%m", Listen.started_at))
    ).all()
    month_totals = {
        int(row[0]): {"listen_count": row[1], "listened_seconds": row[2]}
        for row in monthly
    }
    return {
        "year": year,
        "listen_count": counts[0],
        "listened_seconds": counts[1],
        "top_tracks": top_items_for_year(session, user_id, "tracks", start, end),
        "top_artists": top_items_for_year(session, user_id, "artists", start, end),
        "top_albums": top_items_for_year(session, user_id, "albums", start, end),
        "monthly": [
            {
                "month": month,
                "listen_count": month_totals.get(month, {}).get("listen_count", 0),
                "listened_seconds": month_totals.get(month, {}).get("listened_seconds", 0),
            }
            for month in range(1, 13)
        ],
    }


def top_items_for_year(session, user_id: str, kind: str, start: datetime, end: datetime):
    filters = [Listen.user_id == user_id, Listen.started_at >= start, Listen.started_at < end]
    if kind == "tracks":
        key = (Listen.track_id, Listen.title, Listen.artist, Listen.album)
    elif kind == "artists":
        key = (Listen.artist, Listen.artist)
    else:
        key = (Listen.album, Listen.album, Listen.artist)
    rows = session.execute(
        select(
            key[0], *key[1:],
            func.count(Listen.id).label("listen_count"),
            func.sum(Listen.listened_seconds).label("listened_seconds"),
        )
        .where(*filters)
        .group_by(*key)
        .order_by(func.count(Listen.id).desc(), func.sum(Listen.listened_seconds).desc())
        .limit(10)
    ).all()
    count_index = len(key)
    return [
        {
            "name": row[0],
            "listen_count": row[count_index],
            "listened_seconds": row[count_index + 1] or 0,
        }
        if kind == "artists" else
        {
            ("track_id" if kind == "tracks" else "album"): row[0],
            "title" if kind == "tracks" else "name": row[1],
            "artist": row[2],
            "listen_count": row[count_index],
            "listened_seconds": row[count_index + 1] or 0,
        }
        for row in rows
    ]
