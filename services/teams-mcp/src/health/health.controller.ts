import { Controller, Get } from '@nestjs/common';
import { HealthCheck, HealthCheckService } from '@nestjs/terminus';
import { DatabaseHealthIndicator } from './database-health.indicator';
import { MsGraphConnectivityHealthIndicator } from './ms-graph-connectivity-health.indicator';

@Controller('health')
export class HealthController {
  public constructor(
    private readonly healthCheckService: HealthCheckService,
    private readonly databaseIndicator: DatabaseHealthIndicator,
    private readonly connectivityIndicator: MsGraphConnectivityHealthIndicator,
  ) {}

  @Get()
  @HealthCheck()
  public check() {
    return this.healthCheckService.check([
      () => this.databaseIndicator.check('database'),
      () => this.connectivityIndicator.check('connectivity'),
    ]);
  }
}
