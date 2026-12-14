"""Execute the real Decompile.java with isolated API stubs, never a Ghidra project."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "tools/ghidra_scripts/Decompile.java"
JAVA = shutil.which("java")
JAVAC = shutil.which("javac")

# Only the API surface used by Decompile.java. The executable import path points to
# a separate temporary folder, as it would in a private copy of a shared project.
STUBS = {
    "ghidra/program/model/address/Address.java": """
package ghidra.program.model.address;
public class Address {
    private final long offset;
    public Address(long offset) { this.offset = offset; }
    public long getOffset() { return offset; }
}
""",
    "ghidra/program/model/listing/Function.java": """
package ghidra.program.model.listing;
import ghidra.program.model.address.Address;
public class Function {
    public String getName() { return "fixture"; }
    public Address getEntryPoint() { return new Address(0x140000010L); }
}
""",
    "ghidra/app/script/GhidraScript.java": """
package ghidra.app.script;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
public abstract class GhidraScript {
    protected Program currentProgram = new Program();
    protected Object monitor = null;
    protected abstract void run() throws Exception;
    protected String[] getScriptArgs() { return new String[]{"0x10", "0x140000010"}; }
    protected Address toAddr(long v) { return new Address(v); }
    protected Function getFunctionContaining(Address a) { return new Function(); }
    protected void disassemble(Address a) {}
    protected Function createFunction(Address a, String name) { return new Function(); }
    protected void println(String s) { System.out.println(s); }
    public static class Program {
        public Address getImageBase() { return new Address(0x140000000L); }
        public String getName() { return System.getenv("FIXTURE_PROGRAM"); }
        public String getExecutablePath() { return System.getenv("FIXTURE_IMPORT"); }
    }
}
""",
    "ghidra/app/decompiler/DecompInterface.java": """
package ghidra.app.decompiler;
import ghidra.app.script.GhidraScript.Program;
import ghidra.program.model.listing.Function;
public class DecompInterface {
    public void openProgram(Program p) {}
    public DecompileResults decompileFunction(Function f, int timeout, Object monitor) {
        return new DecompileResults();
    }
    public void dispose() {}
}
""",
    "ghidra/app/decompiler/DecompileResults.java": """
package ghidra.app.decompiler;
public class DecompileResults {
    public boolean decompileCompleted() { return true; }
    public DecompileResults getDecompiledFunction() { return this; }
    public String getC() { return "void fixture(void) {}"; }
    public String getErrorMessage() { return ""; }
}
""",
    "RunDecompile.java": """
public class RunDecompile {
    public static void main(String[] args) throws Exception { new Decompile().run(); }
}
""",
}


@unittest.skipUnless(JAVA and JAVAC, "needs a JDK for the isolated Java fixture")
class DecompileOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.fixture.cleanup)
        cls.root = Path(cls.fixture.name)
        sources = []
        for name, source in STUBS.items():
            path = cls.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
            sources.append(str(path))
        shutil.copyfile(SCRIPT, cls.root / "Decompile.java")
        sources.append(str(cls.root / "Decompile.java"))
        result = subprocess.run([JAVAC, "-d", str(cls.root), *sources],
                                capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)

    def test_private_output_ignores_original_import_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            imported = root / "original import"
            imported.mkdir()
            binary = imported / "Game.dll"
            binary.write_text("synthetic fixture")
            for program in ("D2RLoader_fixture_dump.exe", "Game.dll"):
                with self.subTest(program=program):
                    output = root / program / "private work" / "decomp"
                    result = self.run_script(binary, program, str(output))
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    expected = output if program.startswith("D2RLoader") else output / program
                    self.assertEqual(list(output.rglob("*.c")), [expected / "0x10.c"])
                    self.assertIn("void fixture(void) {}", (expected / "0x10.c").read_text())
                    self.assertEqual(result.stdout.count("DECOMP 0x10"), 2)
                    self.assertEqual(list(imported.iterdir()), [binary])

    def test_missing_output_fails_without_writing_to_import_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            imported = Path(tmp)
            for value in (None, "", "   "):
                with self.subTest(output=value):
                    result = self.run_script(imported / "Game.dll", "Game.dll", value)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Set MODKIT_GHIDRA_OUT", result.stderr)
                    self.assertEqual(list(imported.iterdir()), [])

    def run_script(self, binary, program, output):
        env = dict(os.environ, FIXTURE_IMPORT=str(binary), FIXTURE_PROGRAM=program)
        env.pop("MODKIT_GHIDRA_OUT", None)
        if output is not None:
            env["MODKIT_GHIDRA_OUT"] = output
        return subprocess.run([JAVA, "-cp", str(self.root), "RunDecompile"],
                              capture_output=True, text=True, env=env, timeout=30)


if __name__ == "__main__":
    unittest.main()
