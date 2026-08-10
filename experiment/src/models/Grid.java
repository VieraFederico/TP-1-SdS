package models;

import java.util.*;

public class Grid {
    private final int N;
    private final int L;
    private final List<Particle> particles;
    private final Random random = new Random();
    private static final int[][] OFFSETS = {{-1, -1}, {-1, 0}, {-1, 1}, { 0, -1}, { 0, 0}, { 0, 1}, { 1, -1}, { 1, 0}, { 1, 1}};

    @SuppressWarnings("unchecked")
    public Grid(int N, int L) {
        this.N = N;
        this.L = L;
        this.particles = new ArrayList<>();
    }

    public int getN() {
        return N;
    }

    public int getL() {
        return L;
    }

    public List<Particle> getParticles() {
        return particles;
    }

    /** Adds a random particle into cell (x, y). Several particles can share a cell. */
    public boolean addRandomParticle(double x, double y) {
        if (particles.size() >= N) {
            return false;
        }
        if (x < 0 || x >= L || y < 0 || y >= L) {
            return false;
        }

        // r_i ~ U[0.23, 0.26]
        double radius = 0.23 + random.nextDouble() * (0.26 - 0.23);
        Particle particle = new Particle(particles.size() + 1, x, y, radius);

        for (Particle other : particles) {
            if (particle.collidesWith(other)) {
                return false;
            }
        }

        particles.add(particle);
        return true;
    }

    @SuppressWarnings("unchecked")
    private List<Particle>[][] buildGrid(double cellSize, int M){
        List<Particle>[][] toReturn = new ArrayList[M][M];
        for (int i = 0; i < M; i++) {
            for (int j = 0; j < M; j++) {
                toReturn[i][j] = new ArrayList<>();
            }
        }

        for (Particle particle : particles) {
            int cx = (int) (particle.getX() / cellSize);
            int cy = (int) (particle.getY() / cellSize);
            toReturn[cx][cy].add(particle);
        }

        return toReturn;
    }

    public Map<Particle,List<Particle>> nearestNeighbour(int M, double distance) {
        double cellSize = (double) L /M;
        if(cellSize <= distance+2*0.26)
            throw new IllegalArgumentException("The algorithm won't work with those arguments. Tip: L/M > rc+2*rmax.");

        List<Particle>[][] grid = buildGrid(cellSize,M);
        Map<Particle,List<Particle>> neighbours = new HashMap<>();

        for (Particle particle : particles) {
            List<Particle> currentNeighbors = new ArrayList<>();

            int cx = (int) (particle.getX() / cellSize);
            int cy = (int) (particle.getY() / cellSize);

            for(int[] offset : OFFSETS){

                int ni = cx + offset[0];
                int nj = cy + offset[1];

                if (ni < 0 || ni >= M || nj < 0 || nj >= M) continue;

                for (Particle candidateNeighbor : grid[ni][nj]) {
                    if (candidateNeighbor == particle) continue;
                    double dx = particle.getX() - candidateNeighbor.getX();
                    double dy = particle.getY() - candidateNeighbor.getY();
                    double rSum = distance + particle.getRadius() + candidateNeighbor.getRadius();
                    if (dx * dx + dy * dy < rSum * rSum) {
                        currentNeighbors.add(candidateNeighbor);
                    }
                }
            }

            neighbours.put(particle, currentNeighbors);

        }

        return neighbours;
    }
}
