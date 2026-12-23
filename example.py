from pathlib import Path
import sys
print('Hello from Python!',sys.argv[1:])
Path('hello.txt').write_text('Python runner OK',encoding='utf-8')
