#include <stddef.h>
struct spi_slave{int x;};struct spi_op{const void*dout;size_t bytesout;void*din;size_t bytesin;};
int spi_setup_slave(unsigned,unsigned,struct spi_slave*);int spi_xfer_vector(const struct spi_slave*,struct spi_op*,size_t);
