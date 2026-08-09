import models.Grid;
import utils.CsvWriter;

import java.io.IOException;
import java.util.Random;

public class Main {
    public static void main(String[] args) throws IOException {
        int N=10;
        if(args.length > 0){
            try{
                N = Integer.parseInt(args[0]);
            }catch(Exception e){
                System.out.println("Invalid argument. N must be an integer. Using default value.");
            }
        }
        int width = 20;
        int height = 20;
        Grid grid = new Grid(N, width, height);
        Random random = new Random();

        int failures = 0;
        while (grid.getParticles().size() < N && failures < N) {
            int x = random.nextInt(width);
            int y = random.nextInt(height);
            failures += grid.addRandomParticle(x, y)? 1 : 0;
        }

        CsvWriter.writeStatic(grid, "static.csv");
        System.out.println("Wrote static.csv");
    }
}
