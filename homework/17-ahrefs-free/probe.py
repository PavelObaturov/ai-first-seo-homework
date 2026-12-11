"""Controlled public API probe. No requests without --execute."""
import argparse,json,sys
from client import AhrefsClient,AhrefsError,DR_VERSION

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true')
    p.add_argument('--max-requests',type=int,default=5)
    p.add_argument('--domain',default='vorota-vam.ru')
    args=p.parse_args(argv)
    paths=['domain-rating-free GET','domain-rating-free POST','domain-rating-top-domains','crawler-ips','crawler-ip-ranges']
    if not args.execute:
        print(json.dumps({'mode':'local_plan_only','network_requests':0,'planned_requests':5,'endpoints':paths}));return 0
    if args.max_requests<5:raise AhrefsError('Probe requires an explicit budget of at least five requests')
    c=AhrefsClient(network_allowed=True,request_budget=args.max_requests)
    c.domain_rating(args.domain);c.domain_ratings([args.domain]);c.top_domains(1,3)
    c._get('crawler-ips',{});c._get('crawler-ip-ranges',{})
    print(json.dumps({'requests':[{k:v for k,v in row.items() if k!='response'} for row in c.requests],'version':DR_VERSION}));return 0

if __name__=='__main__':
    try:sys.exit(main())
    except AhrefsError as error:print(str(error));sys.exit(1)
