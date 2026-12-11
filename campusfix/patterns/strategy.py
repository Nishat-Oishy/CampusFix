# =====================================================================================
# DESIGN PATTERN: STRATEGY (Lecture 8)
#
# Problem:  report lists must be ordered in different ways. The admin chooses the order
#           in the "Sort by" box; waiting tasks must show the oldest first; completed
#           tasks the most recent first. Writing the ORDER BY rule in every page would
#           repeat the same "if" chains everywhere.
# Solution: each way of ordering is its own small class with the same method,
#           order_by(). The page picks a strategy at run time and gives it to the
#           ReportQueryBuilder, which does not need to know which one it got.
#
#   Strategy (interface)  -> SortStrategy
#   Concrete strategies   -> NewestFirst, OldestFirst, MostStudentsFirst, RecentlyUpdatedFirst
#   Context               -> ReportQueryBuilder.sorted_by() in builder.py
# =====================================================================================


class SortStrategy:
    """Interface: every strategy returns an SQL ORDER BY rule for the reports table (alias r)."""

    key = ""
    label = ""

    def order_by(self):
        raise NotImplementedError


class NewestFirst(SortStrategy):
    key, label = "newest", "Newest"

    def order_by(self):
        return "r.created_at DESC, r.report_id DESC"


class OldestFirst(SortStrategy):
    key, label = "oldest", "Oldest"

    def order_by(self):
        return "r.created_at ASC, r.report_id ASC"


class MostStudentsFirst(SortStrategy):
    """Problems that many students joined come first: a simple priority rule."""

    key, label = "affected", "Most students"

    def order_by(self):
        return "affected DESC, r.created_at ASC"


class RecentlyUpdatedFirst(SortStrategy):
    key, label = "updated", "Last updated"

    def order_by(self):
        return "r.updated_at DESC, r.report_id DESC"


SORT_STRATEGIES = {s.key: s for s in (NewestFirst(), OldestFirst(), MostStudentsFirst(), RecentlyUpdatedFirst())}


def sort_strategy(key, default="newest"):
    """Pick a strategy by the value the user chose (falls back to the default)."""
    return SORT_STRATEGIES.get(key) or SORT_STRATEGIES[default]
