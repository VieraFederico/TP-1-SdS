package utils;

import models.Grid;
import models.Particle;

import java.io.FileWriter;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;

public class CsvWriter {
    /**
     * Writes output.csv:
     * N
     * L
     * id,x,y,radius,neighborId1,neighborId2,...
     */
    public static void writeOutput(Grid grid, Map<Particle, List<Particle>> neighbours, String filename)
            throws IOException {
        try (FileWriter writer = new FileWriter(filename)) {
            writer.write(grid.getParticles().size() + "\n");
            writer.write(grid.getL() + "\n");

            List<Particle> ordered = new ArrayList<>(grid.getParticles());
            ordered.sort(Comparator.comparingInt(Particle::getId));

            for (Particle p : ordered) {
                writer.write(p.getId() + "," + p.getX() + "," + p.getY() + "," + p.getRadius());

                List<Particle> ns = new ArrayList<>(neighbours.getOrDefault(p, List.of()));
                ns.sort(Comparator.comparingInt(Particle::getId));
                for (Particle n : ns) {
                    writer.write("," + n.getId());
                }
                writer.write("\n");
            }
        }
    }
}
