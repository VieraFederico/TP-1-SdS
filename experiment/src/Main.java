import models.Grid;
import models.Particle;
import utils.CsvWriter;

import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;

/**
 * CLI entrypoint for the CIM simulation backend.
 *
 * Ideal (used by the Python TUI):
 *   java -cp out Main run --n N --l L --m M --rc RC --wraps false
 *        --reps R [--seed S] --output-dir DIR
 *
 * Legacy:
 *   java -cp out Main [N]
 */
public class Main {
    private static final double R_MAX = 0.26;

    public static void main(String[] args) throws IOException {
        Config cfg = Config.parse(args);
        Path outDir = cfg.outputDir;
        Files.createDirectories(outDir);

        Random random = cfg.seed == null ? new Random() : new Random(cfg.seed);

        // Build particle set once; reuse across reps (same geometry, timed CIM only).
        Grid grid = buildGrid(cfg.n, cfg.l, random);
        if (grid.getParticles().size() < cfg.n) {
            System.err.println(
                "Warning: only placed " + grid.getParticles().size()
                    + " / " + cfg.n + " particles (collision retries exhausted)."
            );
        }

        Map<Particle, List<Particle>> lastNeighbours = null;
        List<TimingRow> timings = new ArrayList<>();

        for (int rep = 0; rep < cfg.reps; rep++) {
            long t0 = System.nanoTime();
            Map<Particle, List<Particle>> neighbours =
                grid.nearestNeighbour(cfg.m, cfg.rc, cfg.wraps);
            long elapsed = System.nanoTime() - t0;
            lastNeighbours = neighbours;
            timings.add(new TimingRow(cfg, rep, elapsed));
        }

        Path outputCsv = outDir.resolve("output.csv");
        CsvWriter.writeOutput(grid, lastNeighbours, outputCsv.toString());
        writeTimingCsv(outDir.resolve("timing.csv"), timings);

        System.out.println(
            "Wrote " + outputCsv.toAbsolutePath()
                + " and timing.csv (reps=" + cfg.reps + ", wraps=" + cfg.wraps + ")"
        );
    }

    private static Grid buildGrid(int n, double l, Random random) {
        Grid grid = new Grid(n, l, random);
        int attempts = 0;
        int maxAttempts = Math.max(10_000, n * 200);
        while (grid.getParticles().size() < n && attempts < maxAttempts) {
            attempts++;
            double x = random.nextDouble() * l;
            double y = random.nextDouble() * l;
            grid.addRandomParticle(x, y);
        }
        return grid;
    }

    private static void writeTimingCsv(Path path, List<TimingRow> rows) throws IOException {
        try (BufferedWriter w = Files.newBufferedWriter(path, StandardCharsets.UTF_8)) {
            w.write("n,m,l,rc,wraps,seed,rep,algorithm_elapsed_ns");
            w.newLine();
            for (TimingRow row : rows) {
                w.write(row.toCsvLine());
                w.newLine();
            }
        }
    }

    private static final class TimingRow {
        final Config cfg;
        final int rep;
        final long elapsedNs;

        TimingRow(Config cfg, int rep, long elapsedNs) {
            this.cfg = cfg;
            this.rep = rep;
            this.elapsedNs = elapsedNs;
        }

        String toCsvLine() {
            String seed = cfg.seed == null ? "" : Integer.toString(cfg.seed);
            return cfg.n + "," + cfg.m + "," + cfg.l + "," + cfg.rc + ","
                + (cfg.wraps ? "true" : "false") + "," + seed + ","
                + rep + "," + elapsedNs;
        }
    }

    private static final class Config {
        int n = 50;
        double l = 20.0;
        int m = 5;
        double rc = 1.0;
        boolean wraps = false;
        int reps = 1;
        Integer seed = null;
        Path outputDir = Path.of(".");

        static Config parse(String[] args) {
            Config cfg = new Config();
            if (args == null || args.length == 0) {
                return cfg;
            }

            // Legacy: single integer N
            if (args.length == 1 && looksLikeInt(args[0])) {
                cfg.n = Integer.parseInt(args[0]);
                return cfg;
            }

            int i = 0;
            if (args[0].equalsIgnoreCase("run")) {
                i = 1;
            }

            while (i < args.length) {
                String a = args[i];
                if (!a.startsWith("--")) {
                    throw usage("Unexpected argument: " + a);
                }
                if (i + 1 >= args.length) {
                    throw usage("Missing value for " + a);
                }
                String v = args[i + 1];
                i += 2;
                switch (a) {
                    case "--n" -> cfg.n = parsePositiveInt(v, "--n");
                    case "--l" -> cfg.l = parsePositiveDouble(v, "--l");
                    case "--m" -> cfg.m = parsePositiveInt(v, "--m");
                    case "--rc" -> cfg.rc = parsePositiveDouble(v, "--rc");
                    case "--wraps" -> cfg.wraps = parseBool(v, "--wraps");
                    case "--reps" -> cfg.reps = parsePositiveInt(v, "--reps");
                    case "--seed" -> cfg.seed = Integer.parseInt(v.trim());
                    case "--output-dir" -> cfg.outputDir = Path.of(v);
                    default -> throw usage("Unknown flag: " + a);
                }
            }

            // CIM validity: L/M > rc + 2*rmax
            double cell = cfg.l / cfg.m;
            double minSide = cfg.rc + 2.0 * R_MAX;
            if (cell <= minSide) {
                throw new IllegalArgumentException(
                    String.format(
                        Locale.ROOT,
                        "Invalid M: need L/M > rc+2*rmax (got L/M=%.6f, rc+2*rmax=%.6f). Tip: lower M.",
                        cell,
                        minSide
                    )
                );
            }
            return cfg;
        }

        private static boolean looksLikeInt(String s) {
            try {
                Integer.parseInt(s.trim());
                return true;
            } catch (Exception e) {
                return false;
            }
        }

        private static int parsePositiveInt(String v, String flag) {
            int x = Integer.parseInt(v.trim());
            if (x < 1) {
                throw usage(flag + " must be >= 1");
            }
            return x;
        }

        private static double parsePositiveDouble(String v, String flag) {
            double x = Double.parseDouble(v.trim());
            if (!(x > 0) || Double.isNaN(x) || Double.isInfinite(x)) {
                throw usage(flag + " must be a finite positive number");
            }
            return x;
        }

        private static boolean parseBool(String v, String flag) {
            String s = v.trim().toLowerCase(Locale.ROOT);
            if (s.equals("true") || s.equals("1") || s.equals("yes")) {
                return true;
            }
            if (s.equals("false") || s.equals("0") || s.equals("no")) {
                return false;
            }
            throw usage(flag + " must be true|false");
        }

        private static IllegalArgumentException usage(String msg) {
            return new IllegalArgumentException(
                msg + "\nUsage:\n"
                    + "  java -cp out Main [N]\n"
                    + "  java -cp out Main run --n N --l L --m M --rc RC --wraps false|true "
                    + "--reps R [--seed S] --output-dir DIR"
            );
        }
    }
}
