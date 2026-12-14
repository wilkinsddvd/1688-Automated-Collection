"""Start a manual trial, or forward the sourcing workbench's search arguments."""
import sys

from pilot import main


if __name__ == '__main__':
    main(['collect', *(sys.argv[1:] or ['--keyword', '自粘理线夹', '--limit', '5'])])
