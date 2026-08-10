import models.Grid;
import models.Particle;
import utils.CsvWriter;

import java.io.IOException;
import java.util.List;
import java.util.Map;
import java.util.Random;

public class Main {
    public static void main(String[] args) throws IOException {
        int N=50;
        if(args.length > 0){
            try{
                N = Integer.parseInt(args[0]);
            }catch(Exception e){
                System.out.println("Invalid argument. N must be an integer. Using default value.");
            }
        }
        int L = 20;
        int M = 5;          // cells per side; must satisfy L/M > rc + 2*rmax
        double rc = 1.0;    // interaction radius
        Grid grid = new Grid(N, L);
        Random random = new Random();

        int failures = 0;
        while (grid.getParticles().size() < N && failures < N) {
            double x = random.nextDouble(L);
            double y = random.nextDouble(L);
            failures += grid.addRandomParticle(x, y)? 1 : 0;
        }

        Map<Particle, List<Particle>> neighbours = grid.nearestNeighbour(M, rc, false);

        CsvWriter.writeOutput(grid, neighbours, "output.csv");
        System.out.println("Wrote output.csv");
    }
}
