"""ctfkit.pwn on small programs compiled here: how they are started, and that what it measures is right."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from ctfkit import pwn

LINUX = sys.platform.startswith("linux") and shutil.which("gcc") and os.uname().machine == "x86_64"
WIN = """#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
void win(){puts("it runs");fflush(stdout);exit(0);}
void ask(){char b[40];puts("Your name?");read(0,b,300);puts("Thanks");}
int main(){setvbuf(stdout,0,2,0);ask();return 0;}"""
MENU = """#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
void note(){char b[72];int n=0;char c;printf("Note: ");while(read(0,&c,1)==1&&c!='\\n')b[n++]=c;puts("Saved");}
void say(){char b[100];printf("Say: ");if(fgets(b,100,stdin))printf(b);}
int main(){char c[8];setvbuf(stdout,0,2,0);setvbuf(stdin,0,2,0);for(;;){printf("1. say\\n2. note\\n> ");if(!fgets(c,8,stdin))return 0;if(*c=='1')say();else if(*c=='2')note();else return 0;}}"""
SAFE = """#include <stdio.h>
int main(){char b[40];setvbuf(stdout,0,2,0);puts("\\033[2JWho are you?");if(fgets(b,40,stdin)){remove("notes.txt");printf("Hi %s",b);}return 0;}"""


@unittest.skipUnless(LINUX, "needs gcc on x86-64 Linux")
class Programs(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="agxpwn-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)

    def build(self, name, source, *flags):
        with open(name + ".c", "w") as fh:
            fh.write(source)
        subprocess.run(["gcc", "-w", "-O0", *flags, "-o", name, name + ".c"], check=True, capture_output=True)
        return name

    def ret_offset(self, name, function="ask"):
        """Where the return address lies, from the code itself: lea rax,[rbp-0x30] means 0x30 + 8."""
        code = subprocess.run(["objdump", "-d", "-M", "intel", name], capture_output=True, text=True).stdout.split(f"<{function}>:")[1].split("\n\n")[0]
        import re
        return int(re.search(r"lea\s+rax,\[rbp-(0x[0-9a-f]+)\]", code)[1], 16) + 8

    @unittest.skipUnless(shutil.which("gdb") and shutil.which("objdump"), "needs gdb and objdump")
    def test_where_the_return_address_lies(self):
        p = self.build("chal", WIN, "-fno-stack-protector", "-no-pie")
        text = pwn.facts(p)
        self.assertIn("64 bit x86-64, no PIE: its addresses are fixed, no canary, NX,", text)
        self.assertIn(f"Too much input overwrites the return address, which lies {self.ret_offset(p)} bytes after the start of your line.", text)
        self.assertIn("It says: Your name? / Thanks", text)
        self.assertNotIn("format string", text)

    @unittest.skipUnless(shutil.which("gdb") and shutil.which("objdump"), "needs gdb and objdump")
    def test_when_more_input_spoils_something_else_first(self):
        """main keeps a pointer that is used before it returns: 1600 bytes crash there, fewer reach the return address of ask alone."""
        src = WIN.replace('puts("Thanks");}', 'puts("Thanks");}\nvoid outer(){char*p[1];p[0]="Bye";ask2(p);puts(p[0]);}').replace("ask();return", "outer();return")
        src = src.replace("void outer", "void ask2(char**p){char b[40];puts(\"Your name?\");read(0,b,2000);puts(p[0]);}\nvoid outer").replace("void ask()", "void unused()")
        p = self.build("chal", src, "-fno-stack-protector", "-no-pie")
        self.assertIn(f"return address, which lies {self.ret_offset(p, 'ask2')} bytes after", pwn.facts(p))

    @unittest.skipUnless(shutil.which("gdb") and shutil.which("objdump"), "needs gdb and objdump")
    def test_a_length_check_that_a_zero_byte_gets_past(self):
        src = WIN.replace('puts("Thanks");', 'if(strlen(b)>40)abort();').replace("#include <stdio.h>", "#include <stdio.h>\n#include <string.h>")
        p = self.build("chal", src, "-fno-stack-protector", "-no-pie")
        text = pwn.facts(p)
        self.assertIn(f"return address, which lies {self.ret_offset(p)} bytes after the start of your line (the line has to have a zero byte near its start", text)

    @unittest.skipUnless(shutil.which("gdb"), "needs gdb")
    def test_behind_a_menu_with_a_canary_and_a_format_string(self):
        text = pwn.facts(self.build("chal", MENU, "-fstack-protector-all", "-pie", "-fPIE"))
        self.assertIn("PIE, canary", text)
        self.assertRegex(text, r"Too much input \(after typing '2'\) overwrites the canary, which lies \d+ bytes after the start of your line")
        self.assertRegex(text, r"What you type \(after typing '1'\) is used as a format string\. Your own text is at %\d+\$p\.")
        k = int(text.split("Your own text is at %")[1].split("$")[0])
        out, _ = pwn.talk(["./chal"], ".", ["1", f"ABCDEFGH%{k}$p"])
        self.assertIn(b"ABCDEFGH0x4847464544434241", out)
        self.assertRegex(text, r"The canary: %\d+\$p")

    def test_an_ordinary_program_and_its_folder_is_left_alone(self):
        with open("notes.txt", "w") as fh:
            fh.write("keep me")
        text = pwn.facts(self.build("chal", SAFE))
        self.assertIn("It says: Who are you?", text)
        self.assertNotIn("Too much input", text)
        self.assertNotIn("format string", text)
        self.assertTrue(os.path.exists("notes.txt"))
        self.assertEqual(pwn.facts("chal.c"), "")

    @unittest.skipUnless(shutil.which("patchelf"), "needs patchelf")
    def test_a_loader_that_is_somewhere_else(self):
        """A challenge made with patchelf, whose files moved when they were packed: nothing starts until the loader is found."""
        p = self.build("chal", WIN, "-no-pie")
        e = pwn.elf(p)
        libc = next(ln.split("=>")[1].split()[0] for ln in subprocess.run(["ldd", p], capture_output=True, text=True).stdout.splitlines() if "libc.so" in ln)
        os.makedirs("glibc/glibc")
        shutil.copy(e["loader"], "glibc/glibc/ld-linux-x86-64.so.2")
        shutil.copy(libc, "glibc/glibc/libc-2.99.so")
        subprocess.run(["patchelf", "--set-interpreter", "./glibc/ld-linux-x86-64.so.2", "--set-rpath", "./glibc/", p], check=True)
        with self.assertRaises(OSError):
            subprocess.run(["./chal"], stdin=subprocess.DEVNULL)
        s = pwn.start(p)
        self.assertIn("looks for its loader where there is none", s["note"])
        self.assertIn(b"Your name?", pwn.talk(s["cmd"], s["cwd"], ["me"])[0])
        with open("/proc/self/maps"):                     # it is the libc that was handed out that is used
            out = subprocess.run(["ldd", s["cmd"][0]], capture_output=True, text=True).stdout
        self.assertIn(os.path.join(self.dir, "found", "libs", "libc.so.6"), out)

    def test_what_cannot_be_started_says_why(self):
        p = self.build("chal", WIN, "-no-pie")
        with open(p, "r+b") as fh:                        # a program for ARM, as far as its header goes
            fh.seek(18)
            fh.write((40).to_bytes(2, "little"))
        text = pwn.facts(p)
        self.assertIn("ARM", text)
        self.assertNotIn("Start it with", text) if not shutil.which("qemu-arm") else None
        self.assertIsNone(pwn.elf(__file__))


if __name__ == "__main__":
    unittest.main()
