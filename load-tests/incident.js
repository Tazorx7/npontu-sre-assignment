import http from 'k6/http';
import { check, sleep } from 'k6';

export const options = {
  scenarios: {
    ramp: {
      executor: 'ramping-vus',
      startVUs: 1,
      stages: [
        { duration: '20s', target: 10 },
        { duration: '40s', target: 40 },
        { duration: '40s', target: 60 },
        { duration: '20s', target: 0 },
      ],
      gracefulRampDown: '10s',
    },
  },
};

export default function () {
  const res = http.get('http://localhost:8080/items', { timeout: '5s' });
  check(res, {
    'status is 200': (r) => r.status === 200,
  });
  sleep(0.1);
}
