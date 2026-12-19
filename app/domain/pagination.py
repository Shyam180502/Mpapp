from typing import Generic, TypeVar, List, Dict, Any
from pydantic import BaseModel

T = TypeVar("T")

class PaginatedResponse(BaseModel, Generic[T]):
    items: List[T]
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool
    has_prev: bool

def paginate_collection(items: List[Any], page: int = 1, page_size: int = 25) -> Dict[str, Any]:
    """
    Enterprise server-side pagination utility for in-memory & database datasets.
    """
    total = len(items)
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 25), 500))
    total_pages = max(1, (total + page_size - 1) // page_size) if total > 0 else 1

    if page > total_pages and total > 0:
        page = total_pages

    start_idx = (page - 1) * page_size
    end_idx = start_idx + page_size
    slice_items = items[start_idx:end_idx]

    return {
        "items": slice_items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_prev": page > 1
    }

