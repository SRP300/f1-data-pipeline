"""
Story engine — turns warehouse FACTS into a templated race recap.

Architecture (deliberate, load-bearing):
    - SQL owns JUDGMENT: each module's query returns raw facts plus a numeric
      *newsworthiness score*.
    - Python owns EXPRESSION: modules turn those facts into words, with phrasing
      variation and formatting.

The public surface is the module interface in :mod:`story_engine.base`.
"""

from story_engine.base import StoryModule, StoryResult

__all__ = ["StoryModule", "StoryResult"]
