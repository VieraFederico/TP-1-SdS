package models;

import java.util.*;

public class Grid {
    private final int N;
    private final double L;
    private final List<Particle> particles;
    private final Random random;

    public Grid(int N, double L) {
        this(N, L, new Random());
    }

    public Grid(int N, double L, Random random) {
        this.N = N;
        this.L = L;
        this.particles = new ArrayList<>();
        this.random = random;
    }

    public double getL() {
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

    public Map<Particle,List<Particle>> nearestNeighbour(int M, double distance, boolean wraps) {
        double side = (double) L /M;
        if(side <= distance+2*0.26)
            throw new IllegalArgumentException("The algorithm won't work with those arguments. Tip: L/M <= rc+2*rmax.");
        Map<Cell,List<Particle>> grid = new HashMap<>();
        for (Particle particle : particles) {
            int i = (int) (particle.getX() / side);
            int j = (int) (particle.getY() / side);
            grid.computeIfAbsent(new Cell(i, j), k -> new ArrayList<>()).add(particle);
        }

        Map<Particle,List<Particle>> neighbours = new HashMap<>();
        if(wraps){
            for(Map.Entry<Cell,List<Particle>> entry : grid.entrySet()) {
                Set<Particle> possible = new HashSet<>();
                possible.addAll(grid.getOrDefault(new Cell((entry.getKey().getI() + 1) % M , entry.getKey().getJ()), new ArrayList<>()));
                possible.addAll(grid.getOrDefault(new Cell((entry.getKey().getI() + 1) % M , (entry.getKey().getJ() + 1) % M), new ArrayList<>()));
                possible.addAll(grid.getOrDefault(new Cell(entry.getKey().getI() , (entry.getKey().getJ() + 1) % M), new ArrayList<>()));
                possible.addAll(grid.getOrDefault(new Cell((entry.getKey().getI() + M - 1) % M , (entry.getKey().getJ() + 1) % M), new ArrayList<>()));
                cellIndexMethod(distance, neighbours, entry, possible, M, true);
            }
        }else{
            for(Map.Entry<Cell,List<Particle>> entry : grid.entrySet()) {
                Set<Particle> possible = new HashSet<>();
                if(entry.getKey().getI() + 1 < M) {
                    possible.addAll(grid.getOrDefault(new Cell(entry.getKey().getI() + 1, entry.getKey().getJ()), new ArrayList<>()));
                    if(entry.getKey().getJ() + 1 < M)
                        possible.addAll(grid.getOrDefault(new Cell(entry.getKey().getI() + 1, entry.getKey().getJ() + 1), new ArrayList<>()));
                }
                if(entry.getKey().getJ() + 1 < M) {
                    possible.addAll(grid.getOrDefault(new Cell(entry.getKey().getI(), entry.getKey().getJ() + 1), new ArrayList<>()));
                    if(entry.getKey().getI() - 1 >= 0)
                        possible.addAll(grid.getOrDefault(new Cell(entry.getKey().getI() - 1, entry.getKey().getJ() + 1), new ArrayList<>()));
                }
                cellIndexMethod(distance, neighbours, entry, possible, M, false);
            }
        }
        return neighbours;
    }

    private void cellIndexMethod(double distance, Map<Particle, List<Particle>> neighbours, Map.Entry<Cell, List<Particle>> entry, Set<Particle> possible, int M, boolean wraps) {
        for(Particle particle : entry.getValue()) {
            for(Particle other : entry.getValue()) {
                if(!particle.equals(other) && Math.hypot(particle.getX() - other.getX(), particle.getY() - other.getY()) <= distance) {
                    neighbours.computeIfAbsent(particle, k -> new ArrayList<>()).add(other);
                }
            }
            for(Particle other : possible) {
                if(!other.equals(particle)) {
                    double dx = particle.getX() - other.getX();
                    double dy = particle.getY() - other.getY();
                    if(wraps){
                        if(dx > (double) L / M) dx = dx - L;
                        if(dy > (double) L / M) dy = dy - L;
                    }
                    if(Math.hypot(dx, dy) <= distance) {
                        neighbours.computeIfAbsent(particle, k -> new ArrayList<>()).add(other);
                        neighbours.computeIfAbsent(other, k -> new ArrayList<>()).add(particle);
                    }
                }
            }
        }
        possible.clear();
    }

    private static class Cell {
        int i;
        int j;
        Cell(int i, int j) {
            this.i = i;
            this.j = j;
        }
        public int getI() {
            return i;
        }
        public int getJ() {
            return j;
        }
        @Override
        public boolean equals(Object o) {
            return o instanceof Cell c && c.i == i && c.j == j;
        }
        @Override
        public int hashCode() {
            return Objects.hash(i, j);
        }
    }
}
