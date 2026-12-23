"""Rebuild ACL 4.2 to 4.4 from checked-in tables without any model calls."""
from pathlib import Path
import subprocess
import sys

if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    for script in ('../check.py', 'aggregate.py', 'main.py', 'ablation.py', 'reuse.py'):
        subprocess.run([sys.executable, str(root / script)], check=True)
    print('Rendered main-supp, ablation-supp and reuse in', root)
