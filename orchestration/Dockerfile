# Airflow image for OwlLens.
# The pipeline code (generator + dbt + ml) runs in its own virtualenv (/opt/owl-venv)
# so its dependencies never clash with Airflow's pinned dependencies.
FROM apache/airflow:3.4.1-python3.11

# /opt is owned by root: create the folder as root and hand it to the airflow user.
# libgomp1 = OpenMP runtime that LightGBM needs.
USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /opt/owl-venv && chown airflow: /opt/owl-venv
USER airflow

COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/owl-venv \
 && /opt/owl-venv/bin/pip install --no-cache-dir --upgrade pip \
 && /opt/owl-venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt
