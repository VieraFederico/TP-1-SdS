package models;

import java.util.*;

public class Grid {
    private static final double R_MIN = 0.23;
    private static final double R_MAX = 0.26;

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

    public boolean addRandomParticle(double x, double y) {
        return addRandomParticle(x, y, false);
    }

    public boolean addRandomParticle(double x, double y, boolean wraps) {
        if (particles.size() >= N) {
            return false;
        }
        if (x < 0 || x >= L || y < 0 || y >= L) {
            return false;
        }

        double radius = R_MIN + random.nextDouble() * (R_MAX - R_MIN);
        if (!wraps && (x - radius < 0 || x + radius > L || y - radius < 0 || y + radius > L)) {
            return false;
        }

        Particle particle = new Particle(particles.size() + 1, x, y, radius);
        for (Particle other : particles) {
            if (overlaps(particle, other, wraps)) {
                return false;
            }
        }

        particles.add(particle);
        return true;
    }

    public Map<Particle,List<Particle>> nearestNeighbour(int M, double distance, boolean wraps) {
        double side = (double) L / M;
        if(side <= distance + 2 * R_MAX)
            throw new IllegalArgumentException("The algorithm won't work with those arguments. Tip: need L/M > rc+2*rmax.");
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
                possible.removeAll(entry.getValue());
                cellIndexMethod(distance, neighbours, entry, possible, true);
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
                cellIndexMethod(distance, neighbours, entry, possible, false);
            }
        }
        return neighbours;
    }

    private void cellIndexMethod(double distance, Map<Particle, List<Particle>> neighbours, Map.Entry<Cell, List<Particle>> entry, Set<Particle> possible, boolean wraps) {
        for(Particle particle : entry.getValue()) {
            for(Particle other : entry.getValue()) {
                if(!particle.equals(other) && areNeighbours(particle, other, distance, wraps)) {
                    addUnique(neighbours, particle, other);
                }
            }
            for(Particle other : possible) {
                if(!particle.equals(other) && areNeighbours(particle, other, distance, wraps)) {
                    addUnique(neighbours, particle, other);
                    addUnique(neighbours, other, particle);
                }
            }
        }
    }

    private boolean areNeighbours(Particle particle, Particle other, double rc, boolean wraps) {
        double dx = Math.abs(particle.getX() - other.getX());
        double dy = Math.abs(particle.getY() - other.getY());
        if(wraps) {
            dx = Math.min(dx, L - dx);
            dy = Math.min(dy, L - dy);
        }
        return Math.hypot(dx, dy) - particle.getRadius() - other.getRadius() < rc;
    }

    private boolean overlaps(Particle particle, Particle other, boolean wraps) {
        double dx = Math.abs(particle.getX() - other.getX());
        double dy = Math.abs(particle.getY() - other.getY());
        if(wraps) {
            dx = Math.min(dx, L - dx);
            dy = Math.min(dy, L - dy);
        }
        return Math.hypot(dx, dy) < particle.getRadius() + other.getRadius();
    }

    private static void addUnique(Map<Particle, List<Particle>> neighbours, Particle particle, Particle other) {
        List<Particle> values = neighbours.computeIfAbsent(particle, k -> new ArrayList<>());
        if(!values.contains(other)) {
            values.add(other);
        }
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
