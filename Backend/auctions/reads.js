import http from 'k6/http';
import { check, sleep } from 'k6';

export const options = {
  vus: 10, duration: '15s',
  thresholds: {
    checks: ['rate==1'],
    http_req_failed: ['rate==0'],
    http_req_duration: ['p(95)<500'],
  },
};

export default function () {
  const page = __ITER % 5 === 4 ? 2 : 1;
  const list = http.get(__ENV.BASE + '/api/active-auctions/?page=' + page);
  if (!check(list, { '24 cards and spotlight from 50 lots': r => r.status === 200 &&
      r.json('matched') === 50 && r.json('page') === page &&
      r.json('featured.highest_bidder') === 'buyer' && r.json('AuctionList').length === 24 })) {
    sleep(1);
    return;
  }
  const id = list.json('AuctionList')[(__VU + __ITER) % 24].id;
  const detail = http.get(__ENV.BASE + '/api/auction/' + id + '/', {tags: {name: 'detail'}});
  check(detail, {
    'correct lot and leader': r => r.status === 200 && r.json('id') === id &&
      r.json('current_bid') === 1350 && r.json('highest_bidder') === 'buyer',
    '20 recent bids': r => r.status === 200 && r.json('bids_List').length === 20,
  });
  sleep(0.2);
}
