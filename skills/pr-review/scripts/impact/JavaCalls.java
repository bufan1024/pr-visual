import com.sun.source.tree.*;
import com.sun.source.util.*;
import java.io.*;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.*;
import javax.lang.model.element.ExecutableElement;
import javax.tools.*;

// Only this helper runs in source-file mode. Snapshot units stay in memory.
class JavaCalls {
    static class Unit extends SimpleJavaFileObject {
        final String text;
        Unit(int id, String name, String text) throws Exception {
            super(new URI("mem", null, "/" + id + "/" + name, null), Kind.SOURCE);
            this.text = text;
        }
        @Override public CharSequence getCharContent(boolean ignore) { return text; }
    }

    static int id(CompilationUnitTree file) {
        return Integer.parseInt(file.getSourceFile().toUri().getPath().split("/")[1]);
    }

    static String decode(String s) {
        return new String(Base64.getDecoder().decode(s), StandardCharsets.UTF_8);
    }

    public static void main(String[] args) throws Exception {
        var input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        var units = new ArrayList<Unit>();
        for (String line; (line = input.readLine()) != null; ) {
            String[] parts = line.split("\t", 2);
            units.add(new Unit(units.size(), decode(parts[0]), decode(parts[1])));
        }
        var compiler = ToolProvider.getSystemJavaCompiler();
        var errors = new HashSet<URI>();
        DiagnosticListener<JavaFileObject> diagnostics = d -> {
            if (d.getKind() == Diagnostic.Kind.ERROR && d.getSource() != null)
                errors.add(d.getSource().toUri());
        };
        try (var manager = compiler.getStandardFileManager(diagnostics, null, StandardCharsets.UTF_8)) {
            manager.setLocationFromPaths(StandardLocation.CLASS_PATH, List.of());
            manager.setLocationFromPaths(StandardLocation.SOURCE_PATH, List.of());
            var task = (JavacTask) compiler.getTask(null, manager, diagnostics,
                List.of("-proc:none", "-implicit:none"), null, units);
            var parsed = task.parse();
            var invalid = Set.copyOf(errors);
            System.out.println(invalid.size());
            task.analyze(); // No generation, processors, project classpath or build scripts.
            Trees trees = Trees.instance(task);
            var positions = trees.getSourcePositions();
            for (var file : parsed) {
                if (invalid.contains(file.getSourceFile().toUri())) continue;
                new TreePathScanner<Void,MethodTree>() {
                    long line(CompilationUnitTree unit, Tree tree, boolean end) {
                        long offset = end ? positions.getEndPosition(unit, tree) - 1
                                          : positions.getStartPosition(unit, tree);
                        return offset < 0 ? -1 : unit.getLineMap().getLineNumber(offset);
                    }

                    @Override public Void visitMethod(MethodTree node, MethodTree parent) {
                        return super.visitMethod(node, node);
                    }

                    @Override public Void visitMethodInvocation(MethodInvocationTree node, MethodTree caller) {
                        var element = trees.getElement(getCurrentPath());
                        var target = element instanceof ExecutableElement ? trees.getPath(element) : null;
                        if (target != null && target.getLeaf() instanceof MethodTree method &&
                            method.getReturnType() != null && !invalid.contains(target.getCompilationUnit().getSourceFile().toUri())) {
                            var callee = target.getCompilationUnit();
                            Tree scope = caller == null ? node : caller;
                            System.out.printf("%d\t%d\t%d\t%d\t%s\t%d\t%d\t%d\t%s.%s%n",
                                id(file), line(file, node.getMethodSelect(), true), line(file, scope, false),
                                line(file, scope, true), caller == null ? "<initializer>" : caller.getName(),
                                id(callee), line(callee, method, false), line(callee, method, true),
                                element.getEnclosingElement(), method.getName());
                        }
                        return super.visitMethodInvocation(node, caller);
                    }
                }.scan(file, null);
            }
        }
    }
}
