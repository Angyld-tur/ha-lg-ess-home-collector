ARG BUILD_FROM
FROM ${BUILD_FROM}

ENV LANG=C.UTF-8

# Install requirements for Python script
COPY requirements.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Copy data for add-on
COPY run.sh /
COPY main.py /
COPY web /web

RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
