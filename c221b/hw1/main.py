import numpy as np
import matplotlib.pyplot as plt
from scipy.sparse.linalg import eigs

hbar = 1
m = 1
L = 10
N = 3000
x = np.linspace(-L, L, N)
dx = x[1] - x[0]

k = 1.0

V = k*np.abs(x)

H = (-hbar**2/(2*m*dx**2)) * (np.diag(-2*np.ones(N)) + np.diag(np.ones(N-1), 1) + np.diag(np.ones(N-1), -1)) + np.diag(V)

num_eigs = 3
eigenvalues, eigenvectors = eigs(H, k=num_eigs, which='SM')

fig, ax = plt.subplots()

for i in range(num_eigs):
    psi = eigenvectors[:, i].real
    ax.plot(x, psi, label=f'E={eigenvalues[i].real:.6f}')

ax.set_xlabel('Position')
ax.set_ylabel('Wave function')
ax.legend()

plt.show()