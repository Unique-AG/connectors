import { Module } from '@nestjs/common';
import { TerminusModule } from '@nestjs/terminus';
import { DrizzleModule } from '~/drizzle/drizzle.module';
import { DatabaseHealthIndicator } from './database-health.indicator';
import { HealthController } from './health.controller';
import { MsGraphConnectivityHealthIndicator } from './ms-graph-connectivity-health.indicator';

@Module({
  imports: [TerminusModule, DrizzleModule],
  controllers: [HealthController],
  providers: [DatabaseHealthIndicator, MsGraphConnectivityHealthIndicator],
})
export class HealthModule {}
