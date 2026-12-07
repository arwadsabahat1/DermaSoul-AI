"""Read-only image-quality inventory; flags are not exclusion decisions."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import signal
import time
import zipfile


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def split_signature(manifest):
    return hashlib.sha256(json.dumps(manifest['samples'],sort_keys=True,separators=(',',':')).encode()).hexdigest()


def measure(path, thumbnail):
    from PIL import Image,ImageFilter,ImageOps,ImageStat
    Image.MAX_IMAGE_PIXELS=64_000_000
    with Image.open(path) as original:
        width,height=original.size
        if width*height>64_000_000:
            raise ValueError('Source exceeds the previously audited pixel bound')
        orientation=original.getexif().get(274,1)
        original.draft('RGB',(720,720))
        image=ImageOps.exif_transpose(original).convert('RGB')
        image.thumbnail((480,480),Image.Resampling.LANCZOS)
        grey=image.convert('L');stats=ImageStat.Stat(grey)
        edges=grey.filter(ImageFilter.FIND_EDGES)
        if edges.width>4 and edges.height>4:edges=edges.crop((2,2,edges.width-2,edges.height-2))
        edge_variance=ImageStat.Stat(edges).var[0]
        entropy=grey.entropy()
        flags=[]
        if min(width,height)<120:flags.append('low_source_resolution')
        if max(width,height)/min(width,height)>4:flags.append('extreme_aspect_ratio')
        if stats.stddev[0]<4 or entropy<3:flags.append('low_information_candidate')
        if edge_variance<12:flags.append('low_detail_candidate')
        if orientation not in (None,1):flags.append('exif_orientation_present')
        # Uniform pale/black borders are review cues only; no skin-colour rule.
        histogram=grey.histogram()
        extreme_fraction=(sum(histogram[:5])+sum(histogram[251:]))/(grey.width*grey.height)
        if extreme_fraction>.45:flags.append('large_blank_or_graphic_regions_candidate')
        image.thumbnail((320,320),Image.Resampling.LANCZOS)
        clean=Image.frombytes('RGB',image.size,image.tobytes())
        clean.save(thumbnail,format='JPEG',quality=90)
    return {'width':width,'height':height,'entropy':round(entropy,4),
            'luminance_stddev':round(stats.stddev[0],4),'edge_variance':round(edge_variance,4),
            'extreme_luminance_fraction':round(extreme_fraction,4),'flags':flags}


def audit(manifest_path,dataset_root,output,expected_signature,checkpoint_every=1000):
    manifest=json.loads(Path(manifest_path).read_text(encoding='utf-8-sig'))
    if split_signature(manifest)!=expected_signature:raise ValueError('Frozen split changed')
    root=Path(dataset_root).resolve();out=Path(output)
    out.mkdir(parents=True,exist_ok=False);thumbs=out/'thumbnails';thumbs.mkdir()
    rows=[{**row,'split':split} for split in ('train','validation','test') for row in manifest['samples'][split]]
    if len({row['path'] for row in rows})!=len(rows):raise ValueError('Repeated input path')
    report={'complete':False,'expected_images':len(rows),'processed_images':0,
            'split_signature':expected_signature,'counts_by_partition':{key:len(value) for key,value in manifest['samples'].items()},
            'automatic_exclusions':0,'source_images_modified':False,
            'application_changed':False,'model_imported':False,'training_performed':False,
            'visual_review_complete':False,'clinical_labels_verified':False,'flag_counts':{},
            'limitations':['Quality thresholds only generate review candidates; valid clinical photographs can trigger them.',
                'No skin-colour heuristic or model confidence is used to decide suitability.',
                'No clinical relabelling, person identification, test predictions or automatic image removal.',
                'Graphics, watermarks and non-skin content require visual review; this numeric scan cannot reliably identify all of them.',
                'Unknown/Normal combines two meanings; flagged non-skin examples require a separate recorded decision.']}
    counts=Counter();index=[];started=time.monotonic();archive=out.parent/'b3-suitability-review.zip'
    def preserve(stage):
        report.update(stage=stage,processed_images=len(index),flagged_images=sum(bool(row['flags']) for row in index),flag_counts=dict(counts),elapsed_seconds=round(time.monotonic()-started,2))
        (out/'summary.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        (out/'index.json').write_text(json.dumps({'split_signature':expected_signature,'images':index},indent=2),encoding='utf-8')
        temporary=archive.with_suffix('.zip.tmp')
        with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_STORED) as stored:
            for path in sorted(out.rglob('*')):
                if path.is_file():stored.write(path,path.relative_to(out))
        temporary.replace(archive)
    def terminated(*args):raise SystemExit('Audit interrupted; partial evidence preserved')
    previous=signal.signal(signal.SIGTERM,terminated)
    try:
        for number,row in enumerate(rows):
            path=(root/row['path']).resolve()
            if not path.is_relative_to(root) or digest(path)!=row['sha256']:
                raise ValueError('Source path or hash differs from the frozen audit')
            thumbnail=f'{number:05d}.jpg'
            try:
                quality=measure(path,thumbs/thumbnail)
            except (OSError,ValueError) as error:
                quality={'flags':['decode_or_size_failure'],'error_type':type(error).__name__}
                thumbnail=None
            record={'number':number,'path':row['path'],'sha256':row['sha256'],
                    'label':row['label'],'split':row['split'],'thumbnail':thumbnail,**quality}
            index.append(record);counts.update(quality['flags'])
            if len(index)%checkpoint_every==0:
                preserve('inventory_in_progress')
                print(json.dumps({'processed':len(index),'total':len(rows),'elapsed_seconds':round(time.monotonic()-started,2)}),flush=True)
        report['complete']=True
        report['source_hashes_verified']=len(index)
        # Deterministic visual queue: flagged rows first, followed by every other
        # row. Identifiers on sheets must hide split, class and model correctness.
        ranked=sorted(index,key=lambda row:(-len(row['flags']),row['number']))
        (out/'review-order.json').write_text(json.dumps({'all_images_included':True,
            'numbers':[row['number'] for row in ranked],'labels_hidden_on_sheets':True},indent=2))
        preserve('inventory_complete_visual_review_pending')
    finally:
        if not report['complete']:preserve('incomplete')
        signal.signal(signal.SIGTERM,previous)
    print(json.dumps(report),flush=True)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--dataset-root',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--split-signature',required=True);args=parser.parse_args()
    audit(args.manifest,args.dataset_root,args.output,args.split_signature)
