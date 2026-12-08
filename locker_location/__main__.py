"""Project command line interface."""
import argparse
import importlib
import sys

COMMANDS={
 'check-workflow':'locker_location.validation',
 'pipeline':'locker_location.pipeline',
 'report':'locker_location.visualization.report',
 'tableau':'locker_location.visualization.tableau',
 'db':'locker_location.database.server',
 'install-tools':'locker_location.database.tools',
 'bootstrap':'locker_location.database.bootstrap',
 'ingest':'locker_location.ingestion.__main__',
 'transform':'locker_location.transform',
 'collect-lockers':'locker_location.data.collect_lockers',
 'collect-census':'locker_location.data.collect_census',
 'download-map':'locker_location.data.download_map',
 'extract-map':'locker_location.data.extract_map',
 'profile':'locker_location.data.profile',
 'validate':'locker_location.data.validate',
 'origin-sensitivity':'locker_location.analysis.origin_sensitivity',
}

def main():
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('command',choices=COMMANDS)
 args,rest=parser.parse_known_args()
 sys.argv=[f'locker-location {args.command}',*rest]
 return importlib.import_module(COMMANDS[args.command]).main() or 0

if __name__=='__main__':raise SystemExit(main())
