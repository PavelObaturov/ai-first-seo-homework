"""Course Drive connector: local plans first, no implicit OAuth or uploads."""
import argparse
import glob
import hashlib
import json
from pathlib import Path
import sys
import gdrive_client as c

BASE=Path(__file__).resolve().parents[2]


def local_files(patterns):
    paths=[]
    for pattern in patterns:
        matched=glob.glob(pattern) if glob.has_magic(pattern) else [pattern]
        if not matched: raise c.DriveError('No local files matched')
        for item in matched:
            path=Path(item).resolve()
            if not path.is_file(): raise c.DriveError('Upload source must be an existing file')
            if path.is_relative_to(BASE/'configs') or path.name in ('token.json','credentials.json','client_secret.json') or path.suffix=='.env':
                raise c.DriveError('Credentials must not be uploaded')
            if path not in paths: paths.append(path)
    if len(paths)>100: raise c.DriveError('Upload batch exceeds 100 files')
    return paths


def main(argv=None):
    parser=argparse.ArgumentParser(description='Drive: локальный план; изменения только с --apply')
    commands=parser.add_subparsers(dest='command',required=True)
    p=commands.add_parser('list');p.add_argument('--folder');p.add_argument('--limit',type=int,default=1000)
    p=commands.add_parser('mkdir');p.add_argument('name');p.add_argument('--parent');p.add_argument('--apply',action='store_true')
    p=commands.add_parser('upload');p.add_argument('files',nargs='+')
    p.add_argument('--folder',required=True);p.add_argument('--convert',action='store_true');p.add_argument('--apply',action='store_true')
    p=commands.add_parser('download');p.add_argument('file_id');p.add_argument('--out',default=str(BASE/'data'/'gdrive'))
    p=commands.add_parser('share');p.add_argument('file_id');p.add_argument('--apply',action='store_true')
    args=parser.parse_args(argv)
    paths=local_files(args.files) if args.command=='upload' else []
    if args.command in ('mkdir','upload','share') and not args.apply:
        details={'mode':'local_plan_only','network_requests':0,'command':args.command,
                 'parameters':{k:v for k,v in vars(args).items() if k!='files'},
                 'files':[{'path':str(p),'bytes':p.stat().st_size,
                           'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths]}
        print(json.dumps(details,ensure_ascii=False,indent=2));return 0
    service=c.build_service()
    if args.command=='list':
        print(json.dumps(c.list_files(service,args.folder,args.limit),ensure_ascii=False,indent=2))
    elif args.command=='mkdir':
        print(json.dumps(c.find_or_create_folder(service,args.name,args.parent,allow_writes=True),ensure_ascii=False))
    elif args.command=='upload':
        for path in paths:
            print(json.dumps(c.upload_file(service,path,args.folder,args.convert,allow_writes=True),ensure_ascii=False))
    elif args.command=='download':
        print(str(c.download_file(service,args.file_id,Path(args.out))))
    elif args.command=='share':
        print(c.share_anyone(service,args.file_id,allow_writes=True))
    return 0


if __name__=='__main__':
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='replace')
    try:sys.exit(main())
    except Exception as error:
        print('[ERROR] '+(str(error) if isinstance(error,c.DriveError) else type(error).__name__))
        sys.exit(1)
