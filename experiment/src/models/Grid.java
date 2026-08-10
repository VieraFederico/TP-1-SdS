package models;

import java.util.*;

public class Grid {
    private final int N;
    private final int L;
    private final List<Particle> particles;
    private final Random random = new Random();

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

    public Map<Particle,List<Particle>> nearestNeighbour(int M, double distance) {
        if((double) L /M <= distance+2*0.26)
            throw new IllegalArgumentException("The algorithm won't work with those arguments. Tip: L/M <= rc+2*rmax.");
        Particle[][] grid = new Particle[M][M];
        Map<Particle,List<Particle>> neighbours = new HashMap<>();
        for (Particle particle : particles) {

        }
        return neighbours;
    }
}
