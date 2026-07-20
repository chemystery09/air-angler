import numpy as np

import matplotlib.pyplot as plt

r = np.linspace(0.01, 4., 1000)

def f(r):

    return 0


def dfdr(phi, r):
    return r, np.gradient(phi, r)

def step(phi, r):
    half_r, slope = dfdr(phi, r)

    r_double, d2phi_dr2 = dfdr(slope, half_r)
    new_phi = (np.sqrt(r_double) * d2phi_dr2)**(2/3)
    new_phi *= 1-np.exp(-r / .1)
    new_phi[d2phi_dr2 < 0] = 0
    new_phi[0] = 1  # Boundary condition at r=0
    new_phi[-1] = 0
    return new_phi


def relaxation(r, num_iterations=100, tolerance=1e-6):
    """Solve differential equation using relaxation method."""
    phi = np.zeros_like(r)
    phi = np.exp(-2*r)
    phi[0] = 1  # Boundary condition at r=0
    phi[-1] = 0
    
    for iteration in range(num_iterations):
        phi_old = phi.copy()
        
        plt.plot(r, phi)
        plt.xlabel('r')
        plt.ylabel('φ(r)')
        plt.title('Solution to Differential Equation')
        plt.grid(True)
        plt.show()

        phi = step(phi, r)



        # Check convergence
        if np.max(np.abs(phi - phi_old)) < tolerance:
            print(f"Converged after {iteration} iterations")
            break
    return phi

# Solve the differential equation
solution = relaxation(r)

