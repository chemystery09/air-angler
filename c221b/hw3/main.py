import numpy as np
from scipy.integrate import odeint
import matplotlib.pyplot as plt

# Differential equation: d²f/dr² = C * f^(3/2) * r^(-1/2)
# Convert to system of first-order ODEs:
# df/dr = g
# dg/dr = C * f^(3/2) * r^(-1/2)

def system(y, r, C):
    print(r)
    f, g = y
    dfdr = g
    dgdr = (C**(3/2)) * (f**(3/2)) * (r**(-1/2))
    return [dfdr, dgdr]

pi = 3.141592653589793

# Parameters
C = (3/40) * (2 * pi)**2 * (3/pi)**.6666  # Change as needed

r = np.linspace(0.01, 10, 1000)  # Avoid r=0 to prevent division by zero
dr = r[1] - r[0]
dV = 4 * pi * r**2 * dr  # Volume element in spherical coordinates

def p(r, u):
    mask = (u + 1/r) > 0
    ret = np.zeros_like(r)
    ret[mask] = (3 / (5*C) * (u + 1/r[mask]))**(3/2)
    return ret

def test(u):
    vals = p(r, u)

    integral = np.sum(dV * vals)

    return integral - 1


def binary_search_u():
    left, right = -10, 10.0
    tolerance = 1e-6
    
    while right - left > tolerance:
        mid = (left + right) / 2

        # print(test(left), test(right), test(mid))
        assert test(left) < 0, "test(left) should be negative"
        assert test(right) > 0, "test(right) should be positive"

        result = test(mid)
        
        if result < 0:
            left = mid
        else:
            right = mid
    
    return (left + right) / 2

u_solution = binary_search_u()
print(f"u = {u_solution}, test(u) = {test(u_solution).sum()}")

ps = p(r, u_solution)

print("Slope:,",(1/dr) * (ps[1] - ps[0]))

def nrg(u):
    vals = p(r, u)
    
    integral = np.sum(dV * (C*vals**(5/3) - vals / r))

    return integral

print(nrg(u_solution))