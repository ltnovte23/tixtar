from pathlib import PurePosixPath

from django import template

from ..photos import photo_credit_for

register = template.Library()


@register.inclusion_tag("tixtar/partials/photo_credit.html")
def photo_credit(path):
    return {"credit": photo_credit_for(PurePosixPath(path).stem) if path else None}
