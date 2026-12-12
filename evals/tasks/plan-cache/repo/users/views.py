from .api import fetch_user


def team_page(member_ids):
    members = [fetch_user(i) for i in member_ids]
    return {"members": members, "count": len(members)}
