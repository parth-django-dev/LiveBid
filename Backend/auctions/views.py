import json
import logging
from datetime import timedelta
from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Count, Min, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from .catalog_cache import CATALOG_KEYS, PAGE_KEYS
from .models import AuctionItem, Bid
from .queries import auction_summaries
from django.core.cache import cache
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


def read_cached(key):
    try:
        return cache.get(key)
    except RedisError as exc:
        logger.warning("Auction cache read failed (%s)", type(exc).__name__)
        return None


def store_cached(key, data, ttl):
    if ttl < 1:
        return
    try:
        cache.set(key, data, timeout=int(ttl))
    except RedisError as exc:
        logger.warning("Auction cache write failed (%s)", type(exc).__name__)



def get_minimum_step(current_price):    
    price = float(current_price)
    if price < 1000:
        return 50.0
    elif price < 10000:
        return 100.0
    elif price < 100000:
        return 500.0
    elif price < 1000000:
        return 5000.0
    elif price < 10000000:
        return 25000.0
    else:
        # 1 Crore / 10M+: minimum step is 100,000 (1 Lakh)
        return 100000.0

PAGE_SIZE = 24
CATALOG_SORTS = {
    "highest_bid": ("-price", "-id"),
    "lowest_bid": ("price", "-id"),
    "ending_soon": ("end_time", "-id"),
    "newest": ("-id",),
}


def active_auctions(request):
    paged = "page" in request.GET
    cache_key = "active_auctions_list"
    if paged:
        status = request.GET.get("status", "live")
        sort = request.GET.get("sort", "highest_bid")
        query = request.GET.get("q", "").strip()
        try:
            page = int(request.GET["page"])
        except ValueError:
            page = 0
        if (not 1 <= page <= 1000000 or status not in ("live", "ended")
                or sort not in CATALOG_SORTS or len(query) > 200):
            return JsonResponse({"error": "Invalid catalog parameters"}, status=400)
        # Cache only the first few default pages. Search terms never become Redis keys.
        cache_key = (PAGE_KEYS.get(page) if not query and
                     status == "live" and sort == "highest_bid" else None)

    if cache_key:
        cached_data = read_cached(cache_key)
        if cached_data is not None:
            return JsonResponse(cached_data)

    now = timezone.now()
    ttl = 5
    items = auction_summaries()
    metadata = {}
    if paged:
        live = Q(is_active=True, end_time__gt=now)
        match = live if status == "live" else ~live
        if query:
            match &= (Q(title__icontains=query) | Q(description__icontains=query)
                      | Q(seller__username__icontains=query))
        counts = AuctionItem.objects.aggregate(
            live=Count("pk", filter=live), total=Count("pk"),
            matched=Count("pk", filter=match), deadline=Min("end_time", filter=live),
        )
        if counts["deadline"]:
            ttl = min(ttl, (counts["deadline"] - now).total_seconds())
        metadata = {"live": counts["live"], "ended": counts["total"] - counts["live"],
                    "matched": counts["matched"], "page": page, "page_size": PAGE_SIZE}
        items = items.filter(match).annotate(price=Coalesce("top_amount", "start_price"))
        offset = (page - 1) * PAGE_SIZE
        if sort == "highest_bid" and page == 1:
            items = items.order_by("-price", "-id")[:PAGE_SIZE + 1]
        else:
            featured = items.order_by("-price", "-id").first()
            grid = items.exclude(pk=featured.pk).order_by(*CATALOG_SORTS[sort]) if featured else items.none()
            items = [featured, *grid[offset:offset + PAGE_SIZE]] if featured else []
    else:
        items = items.order_by("-id")

    AuctionList = []
    for item in items:
        highest_bidder = item.top_user
        current_highest = float(item.top_amount if item.top_amount is not None else item.start_price)
        is_live = bool(item.is_active and item.end_time > now)
        winner = item.winner.username if item.winner else (highest_bidder if not is_live else None)

        if is_live:
            ttl = min(ttl, (item.end_time - now).total_seconds())
        AuctionList.append({
            'id': item.id,
            'title': item.title,
            'description': item.description,
            'image': request.build_absolute_uri(item.image.url) if item.image else None,
            'start_time': item.start_time.isoformat() if hasattr(item.start_time, 'isoformat') else str(item.start_time),
            'end_time': item.end_time.isoformat() if hasattr(item.end_time, 'isoformat') else str(item.end_time),
            'start_price': float(item.start_price),
            'current_bid': current_highest,
            'highest_bidder': highest_bidder,
            'seller': item.seller.username if item.seller else None,
            'is_active': is_live,
            'is_live': is_live,
            'winner': winner,
        })
    response_data = {'AuctionList': AuctionList}
    if paged:
        response_data["featured"] = AuctionList.pop(0) if AuctionList else None
        response_data.update(metadata)
    if cache_key:
        store_cached(cache_key, response_data, ttl)
    return JsonResponse(response_data)


def auction_details(request, id):
    cache_key = f"auction_details_{id}"
    cached_data = read_cached(cache_key)
    if cached_data is not None:
        return JsonResponse(cached_data)

    item = get_object_or_404(auction_summaries(), pk=id)
    item_bids = item.bids.select_related("user").only("id", "amount", "bid_time", "user__username").order_by("-bid_time", "-id")[:20]
    now = timezone.now()
    bids_List = []
    for bid in item_bids:
        bids_List.append({
            'id': bid.id,
            'user': bid.user.username,
            'amount': float(bid.amount),
            'bid_time': bid.bid_time.isoformat()
        })

    highest_bidder = item.top_user
    current_highest = float(item.top_amount if item.top_amount is not None else item.start_price)
    is_live = bool(item.is_active and item.end_time > now)
    winner = item.winner.username if item.winner else (highest_bidder if not is_live else None)
    min_step = get_minimum_step(current_highest)
    min_next_bid = current_highest + min_step
    detail_data = {
        'id': item.id,
        'title': item.title,
        'description': item.description,
        'image': request.build_absolute_uri(item.image.url) if item.image else None,
        'start_time': item.start_time.isoformat(),
        'end_time': item.end_time.isoformat(),
        'start_price': float(item.start_price),
        'current_bid': current_highest,
        'current_price': current_highest,
        'min_step': min_step,
        'min_next_bid': min_next_bid,
        'highest_bidder': highest_bidder,
        'seller': item.seller.username if item.seller else None,
        'is_active': is_live,
        'is_live': is_live,
        'winner': winner,
        'bids_List': bids_List
    }

    ttl = min(3, (item.end_time - now).total_seconds()) if is_live else 3
    store_cached(cache_key, detail_data, ttl)
    return JsonResponse(detail_data)

def my_bids(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    now = timezone.now()
    own_bids = Bid.objects.filter(user=request.user)
    best = own_bids.filter(item_id=OuterRef("pk")).order_by("-amount")
    bid_items = auction_summaries().filter(
        pk__in=own_bids.values("item_id")
    ).annotate(my_best=Subquery(best.values("amount")[:1])).order_by("-id")

    items_data = []
    for item in bid_items:
        my_bid_val = float(item.my_best)
        highest_bidder = item.top_user
        current_highest = float(item.top_amount)
        is_live = bool(item.is_active and item.end_time > now)
        is_leading = (highest_bidder == request.user.username)
        is_winner = bool((not is_live) and (item.winner_id == request.user.pk or highest_bidder == request.user.username))

        items_data.append({
            'id': item.id,
            'title': item.title,
            'description': item.description,
            'image': request.build_absolute_uri(item.image.url) if item.image else None,
            'start_time': item.start_time.isoformat(),
            'end_time': item.end_time.isoformat(),
            'start_price': float(item.start_price),
            'current_bid': current_highest,
            'highest_bidder': highest_bidder,
            'my_highest_bid': my_bid_val,
            'is_live': is_live,
            'is_leading': is_leading,
            'is_winner': is_winner,
        })

    return JsonResponse({'bids': items_data})

def my_listings(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    now = timezone.now()
    items = auction_summaries().filter(seller=request.user).order_by("-id")

    items_data = []
    for item in items:
        highest_bidder = item.top_user
        current_highest = float(item.top_amount if item.top_amount is not None else item.start_price)
        is_live = bool(item.is_active and item.end_time > now)

        items_data.append({
            'id': item.id,
            'title': item.title,
            'description': item.description,
            'image': request.build_absolute_uri(item.image.url) if item.image else None,
            'start_time': item.start_time.isoformat(),
            'end_time': item.end_time.isoformat(),
            'start_price': float(item.start_price),
            'current_bid': current_highest,
            'highest_bidder': highest_bidder,
            'is_live': is_live,
            'winner': item.winner.username if item.winner else (highest_bidder if not is_live else None),
        })

    return JsonResponse({'listings': items_data})

@csrf_exempt
def create_auction(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    title = request.POST.get('title', '').strip()
    description = request.POST.get('description', '').strip()
    start_price_raw = request.POST.get('start_price')
    duration_hours_raw = request.POST.get('duration_hours')
    end_time_raw = request.POST.get('end_time')
    image_file = request.FILES.get('image')

    if not title or not description or not start_price_raw:
        return JsonResponse({'error': 'Title, description, and starting price are required.'}, status=400)

    try:
        start_price = float(start_price_raw)
        if start_price <= 0:
            return JsonResponse({'error': 'Starting price must be greater than 0.'}, status=400)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'Invalid starting price format.'}, status=400)

    now = timezone.now()

    if end_time_raw:
        try:
            end_time = parse_datetime(end_time_raw)
            if not end_time:
                from datetime import datetime
                end_time = datetime.fromisoformat(end_time_raw)
            if timezone.is_naive(end_time):
                end_time = timezone.make_aware(end_time)
            if end_time <= now:
                return JsonResponse({'error': 'End time must be in the future.'}, status=400)
        except Exception:
            return JsonResponse({'error': 'Invalid end time format.'}, status=400)
    elif duration_hours_raw:
        try:
            hours = float(duration_hours_raw)
            end_time = now + timedelta(hours=hours)
        except (ValueError, TypeError):
            return JsonResponse({'error': 'Invalid duration format.'}, status=400)
    else:
        end_time = now + timedelta(hours=24)

    try:
        seller_user = request.user if (hasattr(request, 'user') and request.user.is_authenticated) else None

        item = AuctionItem.objects.create(
            seller=seller_user,
            title=title,
            description=description,
            image=image_file,
            start_time=now,
            end_time=end_time,
            start_price=start_price,
            current_bid=start_price,
            is_active=True
        )

        cache.delete_many(CATALOG_KEYS)
        image_url = None
        if item.image:
            try:
                image_url = item.image.url
            except Exception:
                image_url = None

        return JsonResponse({
            'message': 'Auction listed successfully!',
            'item': {
                'id': item.id,
                'title': item.title,
                'description': item.description,
                'image': image_url,
                'start_price': float(item.start_price),
                'current_bid': float(item.current_bid),
                'end_time': item.end_time.isoformat(),
                'is_live': True
            }
        }, status=201)
    except Exception as e:
        return JsonResponse({'error': f'Failed to create auction: {str(e)}'}, status=500)

# Authentication and Session management views
def get_current_user(request):
    if request.user.is_authenticated:
        return JsonResponse({
            'authenticated': True,
            'user': {
                'id': request.user.id,
                'username': request.user.username,
                'email': request.user.email
            }
        })
    return JsonResponse({'authenticated': False, 'user': None})

def get_csrf_token(request):
    return JsonResponse({'csrfToken': get_token(request)})

@csrf_exempt
def register_user(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)
    
    try:
        data = json.loads(request.body)
        username = data.get('username', '').strip()
        email = data.get('email', '').strip()
        password = data.get('password', '').strip()
    except (json.JSONDecodeError, AttributeError):
        return JsonResponse({'error': 'Invalid request body'}, status=400)

    if not username or not email or not password:
        return JsonResponse({'error': 'Missing required fields'}, status=400)

    if User.objects.filter(username=username).exists():
        return JsonResponse({'error': 'Username already taken'}, status=400)

    # Password complexity validation
    try:
        validate_password(password)
    except DjangoValidationError as e:
        return JsonResponse({'error': ' '.join(e.messages)}, status=400)

    user = User.objects.create_user(username=username, email=email, password=password)
    login(request, user)
    return JsonResponse({
        'message': 'User registered successfully',
        'user': {
            'id': user.id,
            'username': user.username,
            'email': user.email
        }
    }, status=201)

@csrf_exempt
def login_user(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    try:
        data = json.loads(request.body)
        username = data.get('username')
        password = data.get('password')
    except (json.JSONDecodeError, AttributeError):
        return JsonResponse({'error': 'Invalid request body'}, status=400)

    user = authenticate(request, username=username, password=password)
    if user is not None:
        login(request, user)
        return JsonResponse({'message': 'Login successful'})
    else:
        return JsonResponse({'error': 'Invalid credentials'}, status=401)

@csrf_exempt
def logout_user(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)
    
    logout(request)
    return JsonResponse({'message': 'Logged out successfully'})