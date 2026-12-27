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
  const list = http.get(__ENV.BASE + '/api/active-auctions/');
  if (!check(list, { '50 lots': r => r.status === 200 && r.json('AuctionList').length === 50 })) {
    sleep(1);
    return;
  }
  const id = list.json('AuctionList')[(__VU + __ITER) % 50].id;
  const detail = http.get(__ENV.BASE + '/api/auction/' + id + '/', {tags: {name: 'detail'}});
  check(detail, {
    'correct lot and leader': r => r.status === 200 && r.json('id') === id &&
      r.json('current_bid') === 1350 && r.json('highest_bidder') === 'buyer',
    '20 recent bids': r => r.status === 200 && r.json('bids_List').length === 20,
  });
  sleep(0.2);
}
